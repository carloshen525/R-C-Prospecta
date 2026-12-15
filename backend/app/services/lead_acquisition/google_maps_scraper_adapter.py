import re
import unicodedata
import urllib.parse
from typing import List, Dict, Any, Optional, Tuple

from app.core.logging import logger


# Sinônimos por segmento para ampliar a cobertura de buscas no Google Maps
SEGMENT_SYNONYMS = {
    "guincho": ["reboque", "auto socorro", "guincho e reboque"],
    "guinchos": ["guincho", "reboque", "auto socorro"],
    "dentista": ["odontologia", "clinica odontologica", "consultorio odontologico"],
    "advogado": ["advocacia", "escritorio de advocacia"],
    "encanador": ["hidraulica", "desentupimento"],
    "eletricista": ["eletrica", "eletricista 24 horas"],
    "mecanico": ["oficina mecanica", "auto center"],
    "manicure": ["nail designer", "salao de unhas"],
    "salao de beleza": ["salao de cabelo", "cabeleireiro"],
    "pizzaria": ["pizza", "delivery de pizza"],
    "academia": ["crossfit", "musculacao"],
    "imobiliaria": ["imoveis", "corretor de imoveis"],
    "contador": ["contabilidade", "escritorio de contabilidade"],
    "marceneiro": ["marcenaria", "moveis planejados"],
    "vidracaria": ["vidracaria", "vidros"],
    "chaveiro": ["chaveiro 24 horas", "abertura de porta"],
    "borracharia": ["pneu", "loja de pneus"],
    "lava jato": ["lavagem de carros", "estetica automotiva"],
    "pet shop": ["petshop", "banho e tosa"],
    "clinica": ["clinica medica", "consultorio"],
}


def _strip_accents(value: str) -> str:
    try:
        return "".join(
            ch for ch in unicodedata.normalize("NFD", value or "") if unicodedata.category(ch) != "Mn"
        )
    except Exception:
        return value or ""


class GoogleMapsScraperAdapter:
    """
    Adaptador de extração via navegador web (Playwright Headless Chromium).

    Estratégia:
    1. Rola o feed do Google Maps e coleta os links (href) dos resultados.
    2. Executa variações de busca (cidade sem estado/país, sinônimos do segmento,
       modificadores como "24 horas", "perto de", plural etc.) para contornar o
       limite de ~20 resultados por consulta do Google Maps ("visualização limitada").
    3. Deduplica os estabelecimentos e abre cada ficha diretamente para extrair
       telefone, endereço, site, avaliação, categoria, horário e descrição.
    """

    GOOGLE_MAPS_BASE = "https://www.google.com"

    def __init__(self, headless: bool = True):
        self.headless = headless

    def _build_queries(self, segment: str, city: str, state: str, country: str) -> List[str]:
        s = (segment or "").strip()
        c = (city or "").strip()
        st = (state or "").strip()
        co = (country or "").strip()

        queries: List[str] = []
        seen = set()

        def add(q: str):
            clean = re.sub(r"\s+", " ", q).strip()
            key = clean.lower()
            if clean and key not in seen:
                seen.add(key)
                queries.append(clean)

        add(f"{s} {c} {st} {co}")
        add(f"{s} {c} {st}")
        add(f"{s} {c}")
        add(f"{s} em {c}")
        if s and not s.lower().endswith("s"):
            add(f"{s}s {c}")
        add(f"{s} 24 horas {c}")
        add(f"{s} 24h {c}")
        add(f"{s} perto de {c}")
        add(f"{s} {c} e regiao")
        add(f"{s} urgente {c}")
        add(f"{s} {c} centro")

        syn_key = _strip_accents(s).lower().strip()
        for syn in SEGMENT_SYNONYMS.get(syn_key, []):
            add(f"{syn} {c} {st}")
            add(f"{syn} {c}")

        return queries

    @staticmethod
    def _place_key(href: str, name: str) -> str:
        """Chave estável para deduplicar um estabelecimento entre consultas."""
        try:
            # Place ID do Google Maps (ex.: 0x...:0x...) presente no data=
            match = re.search(r"!1s(0x[0-9a-fA-F]+:0x[0-9a-fA-F]+)", href or "")
            if match:
                return match.group(1).lower()
        except Exception:
            pass
        if name:
            norm = re.sub(r"[^a-z0-9]", "", _strip_accents(name).lower())
            if norm:
                return f"name:{norm}"
        return f"url:{(href or '').split('?')[0]}"

    def search(
        self,
        segment: str,
        city: str,
        state: str,
        country: str = "Brasil",
        limit: int = 20
    ) -> List[Dict[str, Any]]:
        queries = self._build_queries(segment, city, state, country)
        logger.info(
            f"[GoogleMapsScraper] Iniciando extração via Chromium para '{segment}' em {city}-{state} "
            f"(limite={limit}, {len(queries)} consultas)"
        )
        results: List[Dict[str, Any]] = []
        collected: List[Tuple[str, str]] = []
        seen_keys = set()

        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            logger.error("[GoogleMapsScraper] Playwright não instalado no ambiente Python.")
            return results

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=self.headless,
                    args=[
                        "--disable-gpu",
                        "--no-sandbox",
                        "--disable-setuid-sandbox",
                        "--disable-dev-shm-usage",
                        "--disable-blink-features=AutomationControlled",
                    ],
                )
                context = browser.new_context(
                    locale="pt-BR",
                    viewport={"width": 1366, "height": 900},
                    user_agent=(
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
                    ),
                )
                page = context.new_page()

                for query in queries:
                    if len(collected) >= limit:
                        break
                    encoded_query = urllib.parse.quote(query)
                    maps_url = f"{self.GOOGLE_MAPS_BASE}/maps/search/{encoded_query}?hl=pt-BR"
                    try:
                        page.goto(maps_url, wait_until="domcontentloaded", timeout=35000)
                        self._accept_consent(page)
                        try:
                            page.wait_for_selector('div[role="feed"], a.hfpxzc, h1', timeout=18000)
                        except Exception:
                            pass
                        page.wait_for_timeout(1200)

                        before = len(collected)
                        has_feed = page.locator('div[role="feed"]').count() > 0 or page.locator("a.hfpxzc").count() > 0
                        if has_feed:
                            self._collect_links_into(page, limit, collected, seen_keys)
                        else:
                            single_name = self._safe_text(page, "h1")
                            if single_name:
                                key = self._place_key(page.url, single_name)
                                if key not in seen_keys:
                                    seen_keys.add(key)
                                    collected.append((single_name, page.url))
                        logger.info(
                            f"[GoogleMapsScraper] Busca '{query}': +{len(collected) - before} novos "
                            f"(total {len(collected)}/{limit})"
                        )
                    except Exception as query_err:
                        logger.warning(f"[GoogleMapsScraper] Falha na busca '{query}': {query_err}")
                        continue

                logger.info(f"[GoogleMapsScraper] Total de estabelecimentos únicos coletados: {len(collected)}")

                # Abre cada ficha em página dedicada para extrair os detalhes completos
                detail_page = context.new_page()
                for idx, (fallback_name, href) in enumerate(collected[:limit]):
                    try:
                        item = self._extract_place_details(
                            detail_page,
                            href=href,
                            fallback_name=fallback_name,
                            segment=segment,
                            city=city,
                            state=state,
                            country=country,
                        )
                        if item and item.get("company_name"):
                            results.append(item)
                            logger.info(
                                f"[GoogleMapsScraper] Extraído [{len(results)}/{min(len(collected), limit)}]: "
                                f"{item['company_name']} | Tel: {item.get('phone')} | Site: {item.get('website')}"
                            )
                    except Exception as card_err:
                        logger.warning(f"[GoogleMapsScraper] Erro ao processar ficha {idx} ({href}): {card_err}")
                        continue
                try:
                    detail_page.close()
                except Exception:
                    pass

                browser.close()

        except Exception as e:
            logger.error(f"[GoogleMapsScraper] Falha geral durante execução do Playwright: {e}")

        logger.info(f"[GoogleMapsScraper] Concluído. Total de leads extraídos: {len(results)}")
        return results

    def _accept_consent(self, page):
        for consent_text in ["Aceitar tudo", "Concordo", "Aceitar", "Eu aceito", "I agree", "Accept all"]:
            try:
                btn = page.get_by_role("button", name=consent_text)
                if btn.count() > 0 and btn.first.is_visible():
                    btn.first.click()
                    page.wait_for_timeout(1200)
                    return
            except Exception:
                continue
        for consent_text in ["Aceitar tudo", "Concordo", "Aceitar", "Eu aceito"]:
            try:
                btn = page.get_by_text(consent_text, exact=True)
                if btn.count() > 0 and btn.first.is_visible():
                    btn.first.click()
                    page.wait_for_timeout(1200)
                    return
            except Exception:
                continue

    def _collect_links_into(
        self,
        page,
        limit: int,
        collected: List[Tuple[str, str]],
        seen_keys: set,
    ):
        """Rola o feed da consulta atual e adiciona links únicos em `collected`."""
        before = len(collected)

        def _harvest():
            try:
                cards = page.locator("a.hfpxzc")
                total = cards.count()
            except Exception:
                total = 0
            for i in range(total):
                if len(collected) >= limit:
                    break
                try:
                    card = cards.nth(i)
                    href = card.get_attribute("href") or ""
                    if not href:
                        continue
                    full_url = urllib.parse.urljoin(self.GOOGLE_MAPS_BASE, href)
                    name = (card.get_attribute("aria-label") or "").strip()
                    key = self._place_key(full_url, name)
                    if key in seen_keys:
                        continue
                    seen_keys.add(key)
                    collected.append((name, full_url))
                except Exception:
                    continue

        _harvest()
        last_cards_count = -1
        no_growth = 0
        max_attempts = 20

        for attempt in range(max_attempts):
            if len(collected) >= limit:
                break
            # Se esta consulta já rendeu bastante e está sem crescer, avança para a próxima
            if no_growth >= 2 and (len(collected) - before) >= 16:
                break

            feed = page.locator('div[role="feed"]')
            try:
                if feed.count() > 0:
                    feed.first.evaluate(
                        "el => { el.scrollTop = el.scrollHeight; el.dispatchEvent(new Event('scroll')); }"
                    )
                else:
                    page.mouse.wheel(0, 4000)
            except Exception:
                try:
                    page.mouse.wheel(0, 4000)
                except Exception:
                    pass

            page.wait_for_timeout(1700)
            _harvest()

            try:
                cards_count = page.locator("a.hfpxzc").count()
            except Exception:
                cards_count = 0

            if cards_count <= last_cards_count:
                no_growth += 1
            else:
                no_growth = 0
            last_cards_count = cards_count

            try:
                end_texts = [
                    "Você chegou ao final da lista",
                    "Você chegou ao fim da lista",
                    "You've reached the end of the list",
                ]
                if any(page.get_by_text(t, exact=False).count() > 0 for t in end_texts):
                    _harvest()
                    break
            except Exception:
                pass

            if no_growth >= 3:
                try:
                    page.mouse.wheel(0, 5000)
                except Exception:
                    pass
                page.wait_for_timeout(1800)
                _harvest()
                break

    @staticmethod
    def _safe_text(page, selector: str) -> Optional[str]:
        try:
            el = page.locator(selector).first
            if el.count() > 0:
                txt = (el.inner_text() or "").strip()
                return txt or None
        except Exception:
            pass
        return None

    def _extract_place_details(
        self,
        page,
        href: str,
        fallback_name: str,
        segment: str,
        city: str,
        state: str,
        country: str,
    ) -> Optional[Dict[str, Any]]:
        try:
            page.goto(href, wait_until="domcontentloaded", timeout=35000)
        except Exception as e:
            logger.debug(f"[GoogleMapsScraper] Timeout ao abrir ficha {href}: {e}")

        try:
            page.wait_for_selector("h1", timeout=15000)
        except Exception:
            pass
        page.wait_for_timeout(900)
        self._accept_consent(page)

        company_name = self._safe_text(page, "h1.DUwDvf") or self._safe_text(page, "h1") or (fallback_name or "").strip()
        if not company_name:
            return None

        # 1. Telefone
        phone = None
        try:
            phone_btns = page.locator('button[data-item-id*="phone"]').all()
            if phone_btns:
                item_id = phone_btns[0].get_attribute("data-item-id") or ""
                if "phone:tel:" in item_id:
                    phone = item_id.split("phone:tel:")[-1].strip()
                else:
                    raw_btn_text = phone_btns[0].inner_text()
                    cleaned = re.sub(r"[^\d\+\(\)\s\-]", "", raw_btn_text).strip()
                    if cleaned:
                        phone = cleaned
        except Exception:
            pass

        # 2. Endereço
        address = None
        try:
            addr_btns = page.locator('button[data-item-id="address"], button[data-item-id*="address"]').all()
            if addr_btns:
                raw_addr = addr_btns[0].inner_text()
                cleaned_addr = re.sub(r"^[^\w\s]+", "", raw_addr).strip()
                if cleaned_addr:
                    address = cleaned_addr
        except Exception:
            pass

        # 3. Website
        website = None
        try:
            web_links = page.locator('a[data-item-id="authority"], a[data-item-id*="authority"]').all()
            if web_links:
                website = web_links[0].get_attribute("href")
            elif page.locator('button[data-item-id*="authority"]').count() > 0:
                wb = page.locator('button[data-item-id*="authority"]').first
                website = wb.get_attribute("data-href") or None
        except Exception:
            pass

        # 4. Avaliação e contagem de reviews
        rating = None
        rating_count = None
        try:
            rating_el = page.locator('div.F7nice span[aria-hidden="true"]').first
            if rating_el.count() > 0:
                r_text = rating_el.inner_text().strip().replace(",", ".")
                rating = float(r_text)
            count_el = page.locator(
                'div.F7nice span[aria-label*="avaliações"], div.F7nice span[aria-label*="reviews"]'
            ).first
            if count_el.count() > 0:
                count_label = count_el.get_attribute("aria-label") or ""
                match = re.search(r"(\d+[\.\d]*)", count_label)
                if match:
                    rating_count = int(match.group(1).replace(".", ""))
        except Exception:
            rating = None
            rating_count = None

        # 5. Categoria / Segmento
        category = segment
        try:
            cat_el = page.locator("button.DkEaL").first
            if cat_el.count() > 0:
                cat_text = cat_el.inner_text().strip()
                if cat_text:
                    category = cat_text
        except Exception:
            pass

        # 6. Horário de funcionamento (quando visível)
        opening_hours = None
        try:
            rows = page.locator("table.eK4R0e tr").all()
            if rows:
                parts = []
                for r in rows[:10]:
                    line = re.sub(r"\s+", " ", r.inner_text() or "").strip()
                    if line:
                        parts.append(line)
                if parts:
                    opening_hours = "; ".join(parts)[:250]
        except Exception:
            pass

        # 7. Descrição pública (quando disponível)
        description = None
        try:
            desc_el = page.locator('div.PYvSYb, div[data-attrid="description"]').first
            if desc_el.count() > 0:
                description = (desc_el.inner_text() or "").strip()[:500]
        except Exception:
            pass
        if not description:
            try:
                meta_desc = page.locator('meta[name="description"]').first
                if meta_desc.count() > 0:
                    content = meta_desc.get_attribute("content") or ""
                    if content and "Google Maps" not in content[:60]:
                        description = content[:500]
            except Exception:
                pass
        if not description:
            description = f"Extraído via Google Maps Scraper em {city} - {state}"

        return {
            "company_name": company_name,
            "phone": phone,
            "raw_phone": phone,
            "address": address or f"{city}, {state}, {country}",
            "city": city,
            "state": state,
            "country": country,
            "website": website,
            "category": category,
            "segment": segment,
            "rating": rating,
            "rating_count": rating_count,
            "description": description,
            "opening_hours": opening_hours,
            "source": "Google Maps (Scraper)",
        }
