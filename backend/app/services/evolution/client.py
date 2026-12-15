import re
import httpx
from typing import Tuple, Dict, Any, Optional
from app.config import settings
from app.core.exceptions import EvolutionAPIException
from app.core.logging import logger

class EvolutionAPIClient:
    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        instance_name: Optional[str] = None,
        db: Optional[Any] = None,
    ):
        if db:
            from app.models.setting import Setting
            try:
                # Prefere a instância padrão do tenant; se não houver, usa as configurações
                try:
                    from app.models.whatsapp_instance import WhatsAppInstance
                    inst = db.query(WhatsAppInstance).order_by(
                        WhatsAppInstance.is_default.desc(), WhatsAppInstance.id.asc()
                    ).first()
                    if inst:
                        if inst.api_url and not base_url:
                            base_url = inst.api_url
                        if inst.api_key and not api_key:
                            api_key = inst.api_key
                        if inst.instance_name and not instance_name:
                            instance_name = inst.instance_name
                except Exception:
                    pass

                for s in db.query(Setting).all():
                    if s.key == "EVOLUTION_API_URL" and s.value and not base_url:
                        base_url = s.value.strip()
                    elif s.key == "EVOLUTION_API_KEY" and s.value and not api_key:
                        api_key = s.value.strip()
                    elif s.key == "EVOLUTION_INSTANCE_NAME" and s.value and not instance_name:
                        instance_name = s.value.strip()
            except Exception as db_err:
                logger.warning(f"Erro ao carregar settings da Evolution do banco: {db_err}")

        raw_url = (base_url or settings.EVOLUTION_API_URL or "").strip().rstrip("/")
        if raw_url and not raw_url.startswith("http://") and not raw_url.startswith("https://"):
            raw_url = f"https://{raw_url}"
        self.config_error: Optional[str] = None
        if raw_url:
            from app.core.url_validation import validate_evolution_url
            try:
                raw_url = validate_evolution_url(raw_url)
            except ValueError as url_err:
                self.config_error = str(url_err)
        self.base_url = raw_url
        self.api_key = (api_key or settings.EVOLUTION_API_KEY or "").strip()
        self.instance_name = (instance_name or settings.EVOLUTION_INSTANCE_NAME or "").strip()

    def _get_headers(self) -> Dict[str, str]:
        return {
            "apikey": self.api_key,
            "Content-Type": "application/json"
        }

    def check_connection(self) -> Tuple[bool, str, Dict[str, Any]]:
        """Verifica o estado da conexão e da instância na Evolution API"""
        if self.config_error:
            return False, self.config_error, {}
        if not self.base_url:
            return False, "URL do servidor Evolution API não informada.", {}
        if not self.instance_name:
            return False, "Nome da instância não informado.", {}
        if not self.api_key:
            return False, "API Key da Evolution não informada.", {}

        url = f"{self.base_url}/instance/connectionState/{self.instance_name}"
        try:
            with httpx.Client(timeout=12.0, verify=False) as client:
                res = client.get(url, headers=self._get_headers())
                if res.status_code == 200:
                    try:
                        data = res.json()
                    except Exception:
                        data = {"raw": res.text}

                    state = data.get("instance", {}).get("state") or data.get("state") or "unknown"
                    if str(state).lower() in ("open", "connected"):
                        return True, f"Conexão realizada com sucesso! Instância conectada ao WhatsApp (Status: {state}).", data
                    if str(state).lower() in ("close", "closed", "disconnected"):
                        return False, f"Instância encontrada, porém desconectada do WhatsApp (Status: {state}). Abra o painel da Evolution e escaneie o QR Code.", data
                    return False, f"Instância em estado transitório (Status: {state}).", data
                
                if res.status_code in (401, 403):
                    return False, "API Key inválida ou não autorizada pelo servidor da Evolution API.", {}
                if res.status_code == 404:
                    return False, f"Instância '{self.instance_name}' não encontrada no servidor Evolution. Verifique o nome.", {}

                return False, f"Servidor Evolution retornou status {res.status_code}: {res.text[:120]}", {}
        except httpx.ConnectError:
            return False, f"Não foi possível conectar ao servidor Evolution em {self.base_url}. Verifique se a URL está correta.", {}
        except httpx.TimeoutException:
            return False, "Tempo limite esgotado ao tentar comunicar com a Evolution API (Timeout).", {}
        except Exception as e:
            logger.error(f"Erro ao verificar conexão Evolution API: {e}")
            return False, f"Falha de conexão com a Evolution API: {str(e)}", {}

    def ensure_instance_and_get_qr(self) -> Tuple[bool, str, str, Dict[str, Any]]:
        """
        Garante que a instância existe na Evolution API e retorna o QR Code.
        Retorno: (sucesso, tipo, mensagem, dados)
        tipo: 'connected' (já conectada), 'qr' (QR disponível) ou 'error'.
        """
        if self.config_error:
            return False, "error", self.config_error, {}
        if not self.base_url:
            return False, "error", "URL do servidor Evolution API não informada. Configure nas Configurações.", {}
        if not self.instance_name:
            return False, "error", "Nome/identificador da instância não informado.", {}
        if not self.api_key:
            return False, "error", "API Key da Evolution não informada. Configure nas Configurações.", {}

        base = self.base_url
        headers = self._get_headers()
        try:
            with httpx.Client(timeout=20.0, verify=False) as client:
                state_res = client.get(f"{base}/instance/connectionState/{self.instance_name}", headers=headers)
                if state_res.status_code == 200:
                    try:
                        state_data = state_res.json()
                    except Exception:
                        state_data = {}
                    state = str(
                        (state_data.get("instance") or {}).get("state")
                        or state_data.get("state")
                        or ""
                    ).lower()
                    if state in ("open", "connected"):
                        return True, "connected", "Instância já está conectada ao WhatsApp.", state_data

                # Cria a instância se ainda não existir (404) ou se a checagem não confirmar existência
                if state_res.status_code == 404:
                    # Antes de criar, verifica se já existe uma instância equivalente na Evolution
                    # (ex.: registro "carlos-1" vs instância existente "Carlos1")
                    skip_create = False
                    try:
                        fr = client.get(f"{base}/instance/fetchInstances", headers=headers)
                        if fr.status_code == 200:
                            desired_norm = re.sub(r"[^a-z0-9]", "", self.instance_name.lower())
                            for item in (fr.json() or []):
                                existing_name = item.get("name") or (item.get("instance") or {}).get("instanceName")
                                if not existing_name:
                                    continue
                                if re.sub(r"[^a-z0-9]", "", str(existing_name).lower()) == desired_norm:
                                    self.instance_name = str(existing_name)
                                    status_existing = str(item.get("connectionStatus") or "").lower()
                                    if status_existing in ("open", "connected"):
                                        return True, "connected", "Instância já está conectada ao WhatsApp.", {
                                            "instance": {"instanceName": self.instance_name, "state": status_existing}
                                        }
                                    skip_create = True
                                    break
                    except Exception:
                        pass

                    if not skip_create:
                        create_payload = {
                            "instanceName": self.instance_name,
                            "integration": "WHATSAPP-BAILEYS",
                            "qrcode": True,
                        }
                        create_res = client.post(f"{base}/instance/create", headers=headers, json=create_payload)
                        if create_res.status_code in (200, 201):
                            try:
                                create_data = create_res.json()
                            except Exception:
                                create_data = {}
                            if self._has_qr_data(create_data):
                                return True, "qr", "QR Code gerado com sucesso.", create_data
                        elif create_res.status_code in (401, 403):
                            return False, "error", "API Key inválida ou sem permissão para criar instância na Evolution.", {}
                        elif create_res.status_code == 404 or "text/html" in create_res.headers.get("content-type", "").lower():
                            return False, "error", (
                                f"A URL configurada da Evolution API ({base}) não respondeu como Evolution API "
                                f"(status {create_res.status_code} ao criar instância). Verifique a URL do servidor "
                                "Evolution nas Configurações."
                            ), {}
                        # 409/400/422 (já existe) ou outros: segue tentando obter o QR via connect
                elif state_res.status_code in (401, 403):
                    return False, "error", "API Key inválida ou não autorizada pela Evolution API.", {}
                elif state_res.status_code not in (200, 404):
                    return False, "error", (
                        f"Evolution API em {base} retornou status {state_res.status_code}: {state_res.text[:150]}"
                    ), {}

                # Solicita o QR Code (connect) da instância
                qr_res = client.get(f"{base}/instance/connect/{self.instance_name}", headers=headers)
                if qr_res.status_code == 200:
                    try:
                        qr_data = qr_res.json()
                    except Exception:
                        qr_data = {"raw": qr_res.text}
                    if self._has_qr_data(qr_data):
                        return True, "qr", "QR Code gerado com sucesso.", qr_data
                    # Algumas versões retornam 200 sem QR quando já conectada
                    if str(qr_data.get("state", "")).lower() in ("open", "connected"):
                        return True, "connected", "Instância já está conectada ao WhatsApp.", qr_data
                    return True, "qr", "Resposta recebida da Evolution.", qr_data
                if qr_res.status_code in (401, 403):
                    return False, "error", "API Key inválida ou não autorizada pela Evolution API.", {}
                if "text/html" in qr_res.headers.get("content-type", "").lower():
                    return False, "error", (
                        f"A URL configurada da Evolution API ({base}) retornou uma página HTML (status {qr_res.status_code}) "
                        "ao gerar o QR Code. Verifique se a URL do servidor Evolution está correta nas Configurações."
                    ), {}
                return False, "error", (
                    f"Evolution API em {base} retornou status {qr_res.status_code} ao gerar QR: {qr_res.text[:150]}"
                ), {}
        except httpx.ConnectError:
            return False, "error", f"Não foi possível conectar ao servidor Evolution em {base}. Verifique a URL.", {}
        except httpx.TimeoutException:
            return False, "error", "Tempo limite esgotado ao comunicar com a Evolution API.", {}
        except Exception as e:
            logger.error(f"Erro ao preparar instância/QR na Evolution API: {e}")
            return False, "error", f"Falha ao comunicar com a Evolution API: {e}", {}

    @staticmethod
    def _has_qr_data(data: Dict[str, Any]) -> bool:
        if not isinstance(data, dict):
            return False
        qr = data.get("qrcode") if isinstance(data.get("qrcode"), dict) else data
        return bool(
            qr.get("base64")
            or qr.get("qrimage")
            or qr.get("code")
            or qr.get("pairingCode")
            or data.get("base64")
            or data.get("pairingCode")
        )

    def send_text_message(self, phone: str, text: str) -> Dict[str, Any]:
        """
        Envia mensagem de texto via WhatsApp usando Evolution API.
        Formata o número conforme exigido pela API.
        """
        if not self.base_url or not self.api_key or not self.instance_name:
            raise EvolutionAPIException("Credenciais da Evolution API não configuradas")

        # Limpa telefone para apenas dígitos (ex: 5516991234567)
        clean_number = re.sub(r"[^\d]", "", phone)
        url = f"{self.base_url}/message/sendText/{self.instance_name}"
        
        payload = {
            "number": clean_number,
            "text": text,
            "options": {
                "delay": 1200,
                "presence": "composing"
            }
        }

        try:
            with httpx.Client(timeout=30.0) as client:
                res = client.post(url, headers=self._get_headers(), json=payload)
                if res.status_code in (200, 201):
                    return res.json()
                else:
                    err_msg = f"Evolution API erro {res.status_code}: {res.text}"
                    logger.error(err_msg)
                    raise EvolutionAPIException(err_msg)
        except Exception as e:
            logger.error(f"Falha no envio de mensagem Evolution: {e}")
            raise EvolutionAPIException(str(e))
