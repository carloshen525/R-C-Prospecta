import re
import urllib.parse
from typing import List, Dict, Any, Optional

from app.core.logging import logger


class GoogleMapsScraperAdapter:
    """
    Adaptador de extração via navegador web (Playwright Headless Chromium).
    Navega pelo Google Maps público, rola o feed lateral de empresas e extrai
    fichas reais de estabelecimentos (nome, telefone, endereço, site e avaliações).

    Estratégia: coleta os links (href) dos resultados no feed e abre cada ficha
    diretamente. Isso evita o problema de o painel de resultados ser substituído
    pela ficha ao clicar no primeiro card (o que interrompia a coleta).
    """

    GOOGLE_MAPS_BASE = "https://www.google.com"

    def __init__(self, headless: bool = True):
        self.headless = headless

    def search(
        self,
        segment: str,
        city: str,
        state: str,
        country: str = "Brasil",
        limit: int = 20
    ) -> List[Dict[str, Any]]:
        location_parts = [p.strip() for p in [city, state, country] if p and p.strip()]
        full_query = f"{segment} {' '.join(location_parts)}".strip()
        encoded_query = urllib.parse.quote(full_query)
        maps_url = f"{self.GOOGLE_MAPS_BASE}/maps/search/{encoded_query}?hl=pt-BR"

        logger.info(f"[GoogleMapsScraper] Iniciando extração via Chromium para: '{full_query}' (limite={limit})")
        results: List[Dict[str, Any]] = []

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

                try:
                    page.goto(maps_url, wait_until="domcontentloaded", timeout=35000)
                except Exception as e:
                    logger.warning(f"[GoogleMapsScraper] Timeout ao carregar página: {e}")

                self._accept_consent(page)

                # Aguarda o feed de resultados ou uma ficha única (busca muito específica)
                try:
                    page.wait_for_selector('div[role="feed"], a.hfpxzc, h1', timeout=20000)
                except Exception as e:
                    logger.warning(f"[GoogleMapsScraper] Resultados não apareceram para '{full_query}': {e}")
                    browser.close()
                    return results

                page.wait_for_timeout(1500)

                links: List[tuple] = []

                has_feed = page.locator('div[role="feed"]').count() > 0 or page.locator("a.hfpxzc").count() > 0
                if has_feed:
                    links = self._collect_result_links(page, limit)
                else:
                    # Página abriu direto em um estabelecimento
                    single_name = self._safe_text(page, "h1")
                    if single_name:
                        links = [(single_name, page.url)]

                logger.info(f"[GoogleMapsScraper] Coletados {len(links)} link(s) de estabelecimentos no feed.")

                # Abre cada ficha em uma página dedicada para extrair os detalhes completos
                detail_page = context.new_page()
                for idx, (fallback_name, href) in enumerate(links):
                    if len(results) >= limit:
                        break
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
                                f"[GoogleMapsScraper] Extraído [{len(results)}/{min(len(links), limit)}]: "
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

    def _collect_result_links(self, page, limit: int) -> List[tuple]:
        """Rola o feed até carregar os links desejados e retorna [(nome, url), ...]."""
        collected: List[tuple] = []
        seen = set()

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
                    key = full_url.split("?")[0]
                    if key in seen:
                        continue
                    name = (card.get_attribute("aria-label") or "").strip()
                    seen.add(key)
                    collected.append((name, full_url))
                except Exception:
                    continue

        _harvest()
        last_cards_count = -1
        no_growth = 0
        max_attempts = max(25, min(150, limit * 3))

        for attempt in range(max_attempts):
            if len(collected) >= limit:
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

            page.wait_for_timeout(1800)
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
                # Última tentativa forçada de rolagem
                try:
                    page.mouse.wheel(0, 5000)
                except Exception:
                    pass
                page.wait_for_timeout(2000)
                _harvest()
                if len(collected) < limit:
                    break

            if attempt > 8 and len(collected) >= 30 and no_growth >= 2:
                break

        return collected[:limit]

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
