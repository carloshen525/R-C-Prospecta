import random
import json
import threading
from datetime import datetime, date, timedelta
from typing import Optional, Tuple, List, Dict, Any
from sqlalchemy.orm import Session
from sqlalchemy import func, and_
from app.config import settings
from app.models.campaign import Campaign
from app.models.lead import Lead
from app.models.campaign_lead import CampaignLead
from app.models.message import Message
from app.models.sending_daily_usage import SendingDailyUsage
from app.models.suppression_list import SuppressionList
from app.models.conversation import Conversation, ConversationEvent
from app.services.evolution.client import EvolutionAPIClient
from app.core.scheduler_rules import (
    is_within_sending_window,
    get_now_in_brazil,
    get_next_allowed_window_start
)
from app.core.exceptions import (
    DailyLimitReachedException,
    OutsideSendingWindowException,
    LeadSuppressedException,
    EvolutionAPIException
)
from app.core.logging import logger
from app.core.tenant import get_current_tenant, tenant_scope

# Evita que o motor automático e o disparo manual processem a fila ao mesmo tempo.
_queue_cycle_lock = threading.Lock()

class CampaignExecutionEngine:
    def __init__(self, db: Session, evolution_client: Optional[EvolutionAPIClient] = None):
        self.db = db
        self.evolution_client = evolution_client or EvolutionAPIClient(db=self.db)

    def get_or_create_daily_usage(self, target_date: Optional[date] = None) -> SendingDailyUsage:
        """Obtém ou cria o registro atômico de uso diário global"""
        if target_date is None:
            target_date = get_now_in_brazil().date()

        limit_val = min(int(getattr(settings, "DAILY_CONTACT_LIMIT", 20)), 20)
        try:
            from app.models.setting import Setting
            s_lim = self.db.query(Setting).filter(Setting.key == "DAILY_CONTACT_LIMIT").first()
            if s_lim and s_lim.value:
                limit_val = min(int(s_lim.value), 20)
        except Exception:
            pass

        usage = self.db.query(SendingDailyUsage).filter(SendingDailyUsage.usage_date == target_date).with_for_update().first()
        if not usage:
            usage = SendingDailyUsage(
                usage_date=target_date,
                contacts_sent_count=0,
                limit_max=limit_val,
                is_limit_reached=False
            )
            self.db.add(usage)
            self.db.commit()
            self.db.refresh(usage)
        else:
            if usage.limit_max != limit_val:
                usage.limit_max = limit_val
                usage.is_limit_reached = (usage.contacts_sent_count >= limit_val)
                self.db.commit()
        return usage

    def can_send_contact_today(self, is_new_contact: bool = True, check_window: bool = True) -> Tuple[bool, str]:
        """
        Verifica se é permitido disparar o contato:
        1. Janela de horário (07:00 às 18:30 America/Sao_Paulo), quando check_window=True.
        2. Se for um novo contato único do dia, verifica se não ultrapassou o limite global de 30.
        """
        # 1. Verifica horário
        if check_window:
            window_open, window_msg = is_within_sending_window()
            if not window_open:
                return False, window_msg

        # 2. Se não é novo contato (ex: followup 2 ou 3 do mesmo lead, ou retry), não consome cota diária
        if not is_new_contact:
            return True, "Horário aberto e contato já contabilizado"

        # 3. Verifica limite diário de contatos únicos
        today_date = get_now_in_brazil().date()
        usage = self.get_or_create_daily_usage(today_date)
        if usage.contacts_sent_count >= usage.limit_max:
            usage.is_limit_reached = True
            self.db.commit()
            return False, f"Limite diário global atingido ({usage.contacts_sent_count}/{usage.limit_max} contatos únicos)"

        return True, "Aprovado para envio"

    def increment_daily_usage_if_first_contact(self, lead_id: int) -> bool:
        """
        Incrementa atomicamente a contagem diária se este lead
        estiver recebendo seu primeiro contato de prospecção hoje.
        """
        today_date = get_now_in_brazil().date()
        
        # Verifica se o lead já recebeu alguma mensagem hoje
        start_of_day = datetime.combine(today_date, datetime.min.time())
        already_sent_today = self.db.query(Message).filter(
            Message.lead_id == lead_id,
            Message.sent_at >= start_of_day,
            Message.status.in_(["enviado", "entregue", "lido"])
        ).first()

        if already_sent_today:
            # Já contabilizado hoje
            return False

        usage = self.get_or_create_daily_usage(today_date)
        if usage.contacts_sent_count >= usage.limit_max:
            usage.is_limit_reached = True
            self.db.commit()
            raise DailyLimitReachedException(f"Limite diário de {usage.limit_max} contatos atingido")

        usage.contacts_sent_count += 1
        if usage.contacts_sent_count >= usage.limit_max:
            usage.is_limit_reached = True
        self.db.commit()
        return True

    def send_lead_sequence(self, lead_id: int, campaign_id: int) -> List[Dict[str, Any]]:
        """
        Envia a sequência completa de mensagens (Partes 1, 2 e 3) para o mesmo lead
        com intervalos naturais de digitação (8 a 14 segundos entre balões).
        Garante rigorosamente que NENHUM lead receba mais de 3 mensagens na sua história.
        """
        import time

        lead = self.db.query(Lead).filter(Lead.id == lead_id).first()
        if not lead:
            return []

        # 1. TRAVA ABSOLUTA: Verifica quantas mensagens já foram enviadas com sucesso para este lead
        already_sent_count = self.db.query(Message).filter(
            Message.lead_id == lead_id,
            Message.status.in_(["enviado", "entregue", "lido"])
        ).count()

        # "contatado" NÃO bloqueia as partes 2 e 3 da sequência em andamento:
        # só bloqueia quando o lead foi marcado como contatado sem nenhuma mensagem enviada.
        blocked_statuses = ("bloqueado", "sem_whatsapp", "respondeu", "interessado", "sem_interesse", "nao_contatar")
        if (
            already_sent_count >= 3
            or lead.status in blocked_statuses
            or (lead.status == "contatado" and already_sent_count == 0)
        ):
            logger.warning(f"[ANTI-DUPLICIDADE] Lead {lead_id} ({lead.company_name}) já possui {already_sent_count} msgs enviadas ou status={lead.status}. Cancelando pendentes.")
            self.db.query(Message).filter(
                Message.lead_id == lead_id,
                Message.status.in_(["pendente", "na_fila"])
            ).update({"status": "cancelado", "error_message": "Cancelado: Lead já recebeu o limite máximo de 3 mensagens"}, synchronize_session=False)
            lead.status = "contatado" if already_sent_count >= 3 else lead.status
            lead.is_eligible = False
            self.db.commit()
            return []

        # 2. Busca mensagens pendentes e DEDUPLICA por part_number (no máximo uma para parte 1, 2 e 3)
        pending_candidates = self.db.query(Message).filter(
            Message.lead_id == lead_id,
            Message.campaign_id == campaign_id,
            Message.status.in_(["pendente", "na_fila"])
        ).order_by(Message.id.asc()).all()

        seen_parts = set()
        messages_to_send = []
        for pmsg in pending_candidates:
            if pmsg.part_number not in seen_parts and len(messages_to_send) + already_sent_count < 3:
                seen_parts.add(pmsg.part_number)
                messages_to_send.append(pmsg)
            else:
                # Duplicata detectada: cancela imediatamente
                pmsg.status = "cancelado"
                pmsg.error_message = "Cancelado: Mensagem duplicada da mesma sequência"

        self.db.commit()

        # Ordena estritamente por part_number (1 -> 2 -> 3)
        messages_to_send.sort(key=lambda m: m.part_number)

        results = []
        for i, msg in enumerate(messages_to_send):
            if i > 0:
                time.sleep(random.uniform(8.0, 14.0))

            res = self.send_single_message(msg.id)
            results.append(res)

            if res.get("status") in ("error", "failed"):
                # Cancela próximas partes caso uma falhe
                for remaining in messages_to_send[i+1:]:
                    remaining.status = "cancelado"
                    remaining.error_message = f"Cancelado: parte {msg.part_number} falhou no envio"
                self.db.commit()
                break

        # Ao final do envio da sequência, se foram enviadas mensagens, marca o lead como contatado e inelígivel
        total_now = self.db.query(Message).filter(
            Message.lead_id == lead_id,
            Message.status.in_(["enviado", "entregue", "lido"])
        ).count()
        if total_now >= 3:
            lead.status = "contatado"
            lead.is_eligible = False
            self.db.commit()

        return results

    def requeue_legacy_cancelled_followups(self, limit: int = 100) -> int:
        """Recupera as partes 2 e 3 canceladas pelo bug antigo que marcava o lead
        como 'contatado' logo após o envio da parte 1 (deixando só 1 mensagem)."""
        marker = "%lead está em status 'contatado'%"
        candidates = self.db.query(Message).filter(
            Message.part_number.in_([2, 3]),
            Message.status == "cancelado",
            Message.error_message.like(marker),
        ).order_by(Message.id.asc()).limit(limit).all()

        terminal_statuses = ("bloqueado", "sem_whatsapp", "respondeu", "interessado", "sem_interesse", "nao_contatar")
        requeued = 0
        for msg in candidates:
            lead = self.db.query(Lead).filter(Lead.id == msg.lead_id).first()
            if not lead or lead.status in terminal_statuses:
                continue

            sent_count = self.db.query(Message).filter(
                Message.lead_id == lead.id,
                Message.status.in_(["enviado", "entregue", "lido"]),
            ).count()
            if sent_count == 0 or sent_count >= 3:
                continue

            already_pending = self.db.query(Message).filter(
                Message.lead_id == lead.id,
                Message.part_number == msg.part_number,
                Message.status.in_(["pendente", "na_fila"]),
            ).first()
            if already_pending:
                continue

            msg.status = "pendente"
            msg.error_message = None
            msg.scheduled_for = datetime.utcnow()
            lead.status = "mensagens_geradas"
            lead.is_eligible = True
            requeued += 1

        if requeued:
            self.db.commit()
            logger.info(f"[RECUPERAÇÃO] {requeued} follow-ups cancelados pelo bug de status foram reagendados.")

        return requeued

    def process_waiting_queue(
        self,
        max_leads: int = 5,
        apply_min_interval: bool = True,
        use_cycle_lock: bool = True,
        stop_after_first_success: bool = False,
    ) -> Dict[str, Any]:
        """Processa leads aguardando na fila: gera as mensagens quando necessário
        e dispara a sequência completa. É a MESMA rotina usada pelo botão manual
        e pelo motor automático, evitando divergência de comportamento."""
        # O botão manual do usuário pode rodar em paralelo ao ciclo automático;
        # os ciclos automáticos é que não devem se sobrepor.
        if not use_cycle_lock:
            return self._process_waiting_queue_locked(
                max_leads=max_leads,
                apply_min_interval=apply_min_interval,
                stop_after_first_success=stop_after_first_success,
            )

        if not _queue_cycle_lock.acquire(blocking=False):
            logger.info("Fila de prospecção já está sendo processada por outro ciclo.")
            return {"processed": 0, "results": [], "errors": [], "reason": "fila já está sendo processada"}
        try:
            return self._process_waiting_queue_locked(
                max_leads=max_leads,
                apply_min_interval=apply_min_interval,
                stop_after_first_success=stop_after_first_success,
            )
        finally:
            _queue_cycle_lock.release()

    def _process_waiting_queue_locked(
        self,
        max_leads: int = 5,
        apply_min_interval: bool = True,
        stop_after_first_success: bool = False,
    ) -> Dict[str, Any]:
        from app.models.setting import Setting

        status_setting = self.db.query(Setting).filter(Setting.key == "AUTOMATION_STATUS").first()
        if status_setting and status_setting.value and status_setting.value.lower() == "pausada":
            return {"processed": 0, "results": [], "errors": [], "reason": "automação pausada"}

        if apply_min_interval:
            try:
                s_int = self.db.query(Setting).filter(Setting.key == "MIN_INTERVAL_BETWEEN_CONTACTS_SEC").first()
                min_interval = int(s_int.value) if s_int and s_int.value else 180
            except Exception:
                min_interval = 180

            last_sent = self.db.query(Message).filter(
                Message.status == "enviado",
                Message.sent_at.isnot(None)
            ).order_by(Message.sent_at.desc()).first()
            if last_sent and last_sent.sent_at:
                remaining = min_interval - (datetime.utcnow() - last_sent.sent_at).total_seconds()
                if remaining > 0:
                    return {
                        "processed": 0,
                        "results": [],
                        "errors": [],
                        "reason": f"intervalo mínimo entre contatos ({int(remaining)}s restantes)",
                    }

        from app.api.v1.endpoints.automation import get_or_create_system_campaign
        from app.services.message_generator.generator import MessageGeneratorService
        from app.services.ai_providers.ai_service import AIService

        system_camp = get_or_create_system_campaign(self.db)
        if system_camp.status != "ativa":
            logger.info(f"Ativando campanha do sistema {system_camp.id} para a prospecção automática.")
            system_camp.status = "ativa"
            self.db.commit()

        waiting_leads = self.db.query(Lead).filter(
            Lead.status.in_(["novo", "aguardando", "na_fila", "mensagens_geradas"]),
            Lead.is_eligible == True,
            Lead.phone.isnot(None)
        ).order_by(Lead.created_at.asc()).limit(max_leads).all()

        results: List[Dict[str, Any]] = []
        errors: List[str] = []
        processed = 0

        for waiting_lead in waiting_leads:
            try:
                # Recupera mensagens canceladas/falhas de leads elegíveis que ficaram presos na fila
                self._revive_stalled_lead_messages(waiting_lead)

                existing_msgs = self.db.query(Message).filter(Message.lead_id == waiting_lead.id).count()
                if existing_msgs == 0:
                    generator = MessageGeneratorService(db=self.db, ai_service=AIService(db=self.db))
                    try:
                        generator.generate_for_lead(campaign_id=system_camp.id, lead_id=waiting_lead.id)
                    except Exception as gen_err:
                        logger.error(f"Erro ao gerar mensagens para o lead {waiting_lead.id}: {gen_err}")
                        self.db.rollback()
                        try:
                            waiting_lead.status = "erro"
                            self.db.commit()
                        except Exception:
                            self.db.rollback()
                        errors.append(f"{waiting_lead.company_name}: {gen_err}")
                        continue

                seq_res = self.send_lead_sequence(lead_id=waiting_lead.id, campaign_id=system_camp.id)
                results.extend(seq_res)
                if seq_res and any(r.get("status") == "success" for r in seq_res):
                    processed += 1
                    logger.info(f"Lead {waiting_lead.company_name} contatado com sucesso (fila automática).")
                    if stop_after_first_success:
                        break
                else:
                    errors.append(f"{waiting_lead.company_name}: sem envio confirmado")
            except Exception as lead_err:
                self.db.rollback()
                logger.error(f"Erro ao processar lead {waiting_lead.id} na fila: {lead_err}")
                errors.append(f"{waiting_lead.company_name}: {lead_err}")

        return {"processed": processed, "results": results, "errors": errors, "reason": "ok"}

    def _revive_stalled_lead_messages(self, lead: Lead) -> int:
        """Reabre mensagens sem envio de leads elegíveis, inclusive antecessoras
        falhas/canceladas quando uma parte posterior ainda está pendente."""
        sent_parts = {
            part_number
            for (part_number,) in self.db.query(Message.part_number).filter(
                Message.lead_id == lead.id,
                Message.status.in_(("enviado", "entregue", "lido")),
            ).all()
        }
        if len(sent_parts) >= 3:
            return 0

        pending = self.db.query(Message).filter(
            Message.lead_id == lead.id,
            Message.status.in_(("pendente", "na_fila")),
        ).all()

        next_part = next((part for part in (1, 2, 3) if part not in sent_parts), None)
        if next_part is None:
            return 0

        has_later_pending = any(msg.part_number > next_part for msg in pending)
        if pending and not has_later_pending:
            return 0

        stalled_query = self.db.query(Message).filter(
            Message.lead_id == lead.id,
            Message.status.in_(("cancelado", "falhou")),
            Message.part_number.in_([1, 2, 3]),
        )
        if pending:
            stalled_query = stalled_query.filter(Message.part_number == next_part)
        stalled = stalled_query.all()
        if not stalled:
            return 0

        for msg in stalled:
            msg.status = "pendente"
            msg.error_message = None
            msg.sent_at = None
            msg.scheduled_for = datetime.utcnow()

        lead.status = "mensagens_geradas"
        lead.is_eligible = True
        self.db.commit()
        logger.info(f"[RECUPERAÇÃO] {len(stalled)} mensagem(ns) do lead {lead.id} ({lead.company_name}) reabertas para envio.")
        return len(stalled)

    def _touch_automation_heartbeat(self):
        """Registra que o motor automático executou um ciclo (visível em /automation/status)."""
        from app.database import SessionLocal
        from app.models.setting import Setting

        hb_db = SessionLocal()
        try:
            hb = hb_db.query(Setting).filter(Setting.key == "AUTOMATION_HEARTBEAT").first()
            now_iso = datetime.utcnow().isoformat()
            if hb:
                hb.value = now_iso
            else:
                hb_db.add(Setting(key="AUTOMATION_HEARTBEAT", value=now_iso))
            hb_db.commit()
        except Exception as hb_err:
            hb_db.rollback()
            logger.debug(f"Não foi possível registrar heartbeat da automação: {hb_err}")
        finally:
            hb_db.close()

    def _record_last_cycle(self, reason: str, sent: int = 0, details: Optional[List[str]] = None):
        """Grava o resultado do último ciclo para diagnóstico no painel."""
        from app.database import SessionLocal
        from app.models.setting import Setting

        payload = json.dumps({
            "at": datetime.utcnow().isoformat(),
            "reason": reason,
            "sent": sent,
            "details": (details or [])[:5],
        }, ensure_ascii=False)

        lc_db = SessionLocal()
        try:
            last = lc_db.query(Setting).filter(Setting.key == "AUTOMATION_LAST_CYCLE").first()
            if last:
                last.value = payload
            else:
                lc_db.add(Setting(key="AUTOMATION_LAST_CYCLE", value=payload))
            lc_db.commit()
        except Exception as lc_err:
            lc_db.rollback()
            logger.debug(f"Não foi possível registrar o último ciclo da automação: {lc_err}")
        finally:
            lc_db.close()

    def dispatch_next_batch(self, max_messages: int = 5, _tenant_loop: bool = True) -> List[Dict[str, Any]]:
        """
        Processa mensagens prontas para envio da fila.
        Dispara a sequência completa (3 mensagens) para cada lead elegível.
        Funciona 24/7 via Celery Beat, respeitando horários e dias configurados.

        Sem tenant ativo (worker/cron), itera por todos os usuários ativos com
        sessão e contexto isolados. Com tenant ativo (requisição/thread), processa
        somente aquele tenant.
        """
        if _tenant_loop and get_current_tenant() is None:
            from app.models.user import User
            try:
                active_users = self.db.query(User).filter(User.is_active == True).all()
            except Exception:
                active_users = []
            active_ids = [u.id for u in active_users]
            if active_ids:
                from app.database import SessionLocal
                all_results: List[Dict[str, Any]] = []
                for uid in active_ids:
                    with tenant_scope(uid):
                        t_db = SessionLocal()
                        try:
                            t_engine = CampaignExecutionEngine(db=t_db)
                            all_results.extend(t_engine.dispatch_next_batch(
                                max_messages=max_messages,
                                _tenant_loop=False,
                            ))
                        except Exception as tenant_err:
                            logger.warning(f"Erro no ciclo automático do tenant {uid}: {tenant_err}")
                        finally:
                            t_db.close()
                return all_results

        self._touch_automation_heartbeat()
        # 0. Verifica se a automação está Pausada
        from app.models.setting import Setting
        status_setting = self.db.query(Setting).filter(Setting.key == "AUTOMATION_STATUS").first()
        if status_setting and status_setting.value and status_setting.value.lower() == "pausada":
            logger.info("Motor de prospecção: automação está PAUSADA pelo usuário.")
            self._record_last_cycle("automação pausada")
            return []

        # 0.1 Recupera follow-ups (partes 2/3) cancelados pelo bug antigo de status
        try:
            self.requeue_legacy_cancelled_followups()
        except Exception as rec_err:
            logger.warning(f"Falha ao recuperar follow-ups antigos: {rec_err}")

        # 1. Verifica se a janela de horário e dia permitido está aberta
        window_open, window_msg = is_within_sending_window(db=self.db)
        if not window_open:
            logger.info(f"Engine de prospecção em pausa de horário: {window_msg}")
            self._record_last_cycle(f"Janela fechada: {window_msg}")
            return []

        # 1.1 Confirma que a instância do WhatsApp está conectada antes de processar
        try:
            wa_ok, wa_msg, _ = self.evolution_client.check_connection()
            if not wa_ok:
                logger.warning(f"Engine de prospecção parada: WhatsApp indisponível -> {wa_msg}")
                self._record_last_cycle(f"WhatsApp indisponível: {wa_msg}")
                return []
        except Exception as wa_err:
            # Falha na checagem não impede a tentativa de envio; apenas registra.
            logger.warning(f"Falha ao verificar conexão do WhatsApp: {wa_err}")

        now_utc = datetime.utcnow()

        # 2. Verifica se o intervalo mínimo entre LEADS DIFERENTES está sendo respeitado
        # Só bloqueia se houve um lead enviado com sucesso recentemente
        try:
            from app.models.setting import Setting
            s_int = self.db.query(Setting).filter(Setting.key == "MIN_INTERVAL_BETWEEN_CONTACTS_SEC").first()
            min_interval = int(s_int.value) if s_int and s_int.value else 180
        except Exception:
            min_interval = 180

        last_sent_msg = self.db.query(Message).filter(
            Message.status == "enviado",
            Message.sent_at.isnot(None)
        ).order_by(Message.sent_at.desc()).first()

        if last_sent_msg and last_sent_msg.sent_at:
            elapsed = (now_utc - last_sent_msg.sent_at).total_seconds()
            if elapsed < min_interval:
                wait_sec = int(min_interval - elapsed)
                logger.info(f"Aguardando delay de segurança entre leads: {wait_sec}s restantes (mínimo de {min_interval}s configurado).")
                self._record_last_cycle(f"Intervalo mínimo entre contatos: faltam {wait_sec}s")
                return []

        # 3. Busca mensagens pendentes agendadas (partes 1, 2 ou 3).
        # Incluir as partes 2/3 permite retomar sequências interrompidas sem perder follow-ups.
        pending_msgs = self.db.query(Message).join(Campaign).join(Lead).filter(
            Campaign.status == "ativa",
            Lead.status.notin_(["contatado", "bloqueado", "nao_contatar", "respondeu", "interessado", "sem_interesse", "sem_whatsapp", "erro"]),
            Lead.is_eligible == True,
            Message.status.in_(["pendente", "na_fila"]),
            Message.part_number.in_([1, 2, 3]),
            Message.scheduled_for <= now_utc
        ).order_by(Message.scheduled_for.asc()).limit(max_messages * 3).all()

        results = []
        processed_leads = set()
        for fmsg in pending_msgs:
            lead_key = (fmsg.lead_id, fmsg.campaign_id)
            if lead_key in processed_leads:
                continue

            # Follow-up só é processado se a parte anterior já foi enviada
            if fmsg.part_number > 1:
                prev_sent = self.db.query(Message.id).filter(
                    Message.lead_id == fmsg.lead_id,
                    Message.part_number == fmsg.part_number - 1,
                    Message.status.in_(["enviado", "entregue", "lido"]),
                ).first()
                if not prev_sent:
                    continue

            processed_leads.add(lead_key)
            seq_results = self.send_lead_sequence(lead_id=fmsg.lead_id, campaign_id=fmsg.campaign_id)
            results.extend(seq_results)
            # Se o lead foi enviado com sucesso, encerra o lote para aguardar o intervalo do próximo
            if seq_results and any(r.get("status") == "success" for r in seq_results):
                break

        # 4. Se não há mensagens prontas na fila, processa leads aguardando
        # (novo, aguardando, na_fila e mensagens_geradas) com a MESMA rotina do botão manual.
        queue_errors: List[str] = []
        if not results or all(result.get("status") == "skipped" for result in results):
            queue_result = self.process_waiting_queue(
                max_leads=10,
                apply_min_interval=False,
                stop_after_first_success=True,
            )
            results.extend(queue_result.get("results", []))
            queue_errors = queue_result.get("errors", [])

        successful_results = [result for result in results if result.get("status") == "success"]
        if successful_results:
            self._record_last_cycle(
                f"Ciclo enviou {len(successful_results)} mensagem(ns)",
                sent=len(successful_results),
                details=queue_errors,
            )
        elif results:
            reason = (
                results[0].get("message")
                or results[0].get("reason")
                or results[0].get("error")
                or "Nenhuma mensagem confirmada"
            )
            self._record_last_cycle(f"Nenhum envio: {reason}", sent=0, details=queue_errors)
        else:
            reason = queue_errors[0] if queue_errors else "Nenhum lead elegível no momento"
            self._record_last_cycle(reason, sent=0, details=queue_errors)

        return results

    def send_single_message(self, message_id: int) -> Dict[str, Any]:
        """
        Executa todas as validações transacionais e realiza o envio seguro via Evolution API.
        """
        msg = self.db.query(Message).filter(Message.id == message_id).with_for_update().first()
        if not msg:
            return {"status": "error", "message": "Mensagem não encontrada"}

        if msg.status in ("enviado", "entregue", "lido", "cancelado"):
            return {"status": "skipped", "message": f"Mensagem já em status {msg.status}"}

        lead = self.db.query(Lead).filter(Lead.id == msg.lead_id).first()
        campaign = self.db.query(Campaign).filter(Campaign.id == msg.campaign_id).first()

        if not lead or not campaign:
            msg.status = "falhou"
            msg.error_message = "Lead ou Campanha não encontrados"
            self.db.commit()
            return {"status": "failed", "error": msg.error_message}

        # 1. Verifica se a campanha está ativa
        if campaign.status != "ativa":
            return {"status": "skipped", "message": f"Campanha {campaign.name} não está ativa ({campaign.status})"}

        # 2. TRAVA ANTI-DUPLICIDADE RIGOROSA
        # Verifica se o lead já atingiu o limite vitalício de 3 mensagens enviadas
        total_sent_for_lead = self.db.query(Message).filter(
            Message.lead_id == lead.id,
            Message.status.in_(["enviado", "entregue", "lido"])
        ).count()
        if total_sent_for_lead >= 3:
            msg.status = "cancelado"
            msg.error_message = f"Cancelado: Lead já recebeu o teto de 3 mensagens ({total_sent_for_lead} enviadas)"
            lead.status = "contatado"
            lead.is_eligible = False
            self.db.commit()
            return {"status": "cancelled", "reason": msg.error_message}

        # Verifica se o lead não respondeu, foi finalizado ou está na lista de supressão.
        # "contatado" só impede uma NOVA primeira mensagem, nunca as partes 2 e 3 da
        # sequência que já está em andamento.
        blocked_statuses = ("bloqueado", "sem_whatsapp", "respondeu", "interessado", "sem_interesse", "nao_contatar")
        if lead.status in blocked_statuses or (lead.status == "contatado" and msg.part_number == 1):
            msg.status = "cancelado"
            msg.error_message = f"Envio cancelado pois o lead está em status '{lead.status}'"
            self.db.commit()
            return {"status": "cancelled", "reason": msg.error_message}

        suppressed = self.db.query(SuppressionList).filter(SuppressionList.phone == lead.phone).first()
        if suppressed:
            msg.status = "cancelado"
            msg.error_message = f"Lead está na lista de supressão: {suppressed.reason}"
            lead.status = "nao_contatar"
            lead.is_eligible = False
            self.db.commit()
            return {"status": "cancelled", "reason": msg.error_message}

        # 3. Verifica se o envio anterior da sequência (se houver) foi enviado com sucesso
        if msg.part_number > 1:
            prev_msg = self.db.query(Message).filter(
                Message.lead_id == lead.id,
                Message.campaign_id == campaign.id,
                Message.part_number == msg.part_number - 1
            ).first()
            if not prev_msg or prev_msg.status not in ("enviado", "entregue", "lido"):
                return {"status": "skipped", "message": f"Aguardando envio da parte {msg.part_number - 1}"}

        # 4. Verifica regra de limite e janela de horário
        is_first_contact = (msg.part_number == 1)
        can_send, reason = self.can_send_contact_today(is_new_contact=is_first_contact)
        if not can_send:
            logger.info(f"Envio da mensagem {msg.id} postergado: {reason}")
            # Se for por limite diário ou janela fechada, reajusta para a próxima janela
            next_window = get_next_allowed_window_start()
            msg.scheduled_for = next_window.replace(tzinfo=None)
            self.db.commit()
            return {"status": "postponed", "reason": reason, "rescheduled_for": str(msg.scheduled_for)}

        # 5. Se for o primeiro contato, valida se ainda há cota diária disponível
        if is_first_contact:
            can_send_contact, reason_contact = self.can_send_contact_today(is_new_contact=True)
            if not can_send_contact:
                next_window = get_next_allowed_window_start()
                msg.scheduled_for = next_window.replace(tzinfo=None)
                self.db.commit()
                return {"status": "postponed", "reason": reason_contact}

        # 6. Dispara via Evolution API
        try:
            res_evo = self.evolution_client.send_text_message(
                phone=lead.phone,
                text=msg.final_content
            )

            # Se o primeiro contato foi enviado com sucesso, agora sim consome a cota diária
            if is_first_contact:
                try:
                    self.increment_daily_usage_if_first_contact(lead.id)
                except Exception as usage_err:
                    logger.warning(f"Aviso ao contabilizar uso diário: {usage_err}")

            # Extrai ID da mensagem da resposta da Evolution
            evo_id = (
                res_evo.get("key", {}).get("id") or
                res_evo.get("messageId") or
                res_evo.get("id")
            )
            msg.evolution_message_id = evo_id
            msg.status = "enviado"
            msg.sent_at = datetime.utcnow()
            msg.error_message = None

            # Atualiza status do lead e campaign_lead.
            # O lead só é encerrado como "contatado" após a ÚLTIMA parte da sequência;
            # as partes 2 e 3 precisam continuar elegíveis para serem enviadas.
            if msg.part_number == 3:
                lead.status = "contatado"
                lead.is_eligible = False

            cl = self.db.query(CampaignLead).filter(
                CampaignLead.campaign_id == campaign.id,
                CampaignLead.lead_id == lead.id
            ).first()
            if cl:
                cl.status = "enviado"

            # Registra na conversa
            conv = self.db.query(Conversation).filter(Conversation.lead_id == lead.id).first()
            if not conv:
                conv = Conversation(
                    user_id=lead.user_id,
                    lead_id=lead.id,
                    phone=lead.phone,
                    status="aberta",
                    last_message_at=datetime.utcnow(),
                    unread_count=0
                )
                self.db.add(conv)
                self.db.flush()
            else:
                conv.last_message_at = datetime.utcnow()

            event = ConversationEvent(
                conversation_id=conv.id,
                direction="outgoing",
                message_content=msg.final_content,
                evolution_message_id=evo_id,
                raw_payload=res_evo,
                status="sent"
            )
            self.db.add(event)
            self.db.commit()

            return {
                "status": "success",
                "message_id": msg.id,
                "lead_id": lead.id,
                "part": msg.part_number,
                "evolution_message_id": evo_id
            }

        except Exception as e:
            self.db.rollback()
            try:
                fresh_msg = self.db.query(Message).filter(Message.id == message_id).first()
                if fresh_msg:
                    fresh_msg.status = "falhou"
                    fresh_msg.error_message = str(e)
                    # Se o erro indicar que o número não possui WhatsApp, marca lead como sem_whatsapp
                    err_str = str(e).lower()
                    if "exists\":false" in err_str or "not registered" in err_str:
                        fresh_lead = self.db.query(Lead).filter(Lead.id == fresh_msg.lead_id).first()
                        if fresh_lead:
                            fresh_lead.status = "sem_whatsapp"
                            fresh_lead.is_eligible = False
                    self.db.commit()
            except Exception as inner_err:
                logger.error(f"Erro ao salvar status de falha: {inner_err}")
            logger.error(f"Erro ao enviar mensagem {message_id}: {e}")
            return {"status": "error", "error": str(e)}
