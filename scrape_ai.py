import os
import time
import json
import csv
import re
import requests
from bs4 import BeautifulSoup
from seleniumwire import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.common.exceptions import TimeoutException, ElementClickInterceptedException
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from urllib.parse import urljoin, urlparse
from webdriver_manager.chrome import ChromeDriverManager
from dotenv import load_dotenv
from tqdm import tqdm
from datetime import datetime

load_dotenv()

AI_PROVIDER = os.getenv("AI_PROVIDER", "OPENAI").upper()
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY")

HEADERS = {"Content-Type": "application/json"}
MAX_HTML_LENGTH = 15000
MAX_PAGINAS = 50


def sanitize_json_response(text):
    try:
        text = text.strip().strip("` ")
        if text.startswith("json"):
            text = text[4:].strip()
        json_match = re.search(r'{\s*"nombre".*?}', text, re.DOTALL)
        if json_match:
            return json.loads(json_match.group(0))
    except Exception as e:
        print(f"⚠️ Error limpiando JSON: {e}\n{text}")
    return None


def extract_offer_with_openai(html_block, domain):
    url = "https://api.openai.com/v1/chat/completions"
    headers = {
        **HEADERS,
        "Authorization": f"Bearer {OPENAI_API_KEY}"
    }
    model = "gpt-3.5-turbo"
    data = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": (
                    f"Eres un experto en scraping web. Tu tarea es analizar fragmentos HTML y extraer información específica sobre una oferta.\n"
                    f"Requisitos del resultado:\n"
                    f"1. Devuelve solo un objeto JSON válido.\n"
                    f"2. El objeto debe tener los campos: nombre, precio, imagen (URL absoluta válida), enlace (URL absoluta válida).\n"
                    f"3. No inventes datos, no uses 'example.com', 'localhost' ni enlaces genéricos.\n"
                    f"4. Usa URLs del dominio: {domain}\n"
                    f"5. No agregues texto adicional, explicaciones ni markdown. Solo el JSON limpio.\n"
                    f"6. No repitas productos ya mostrados y evita placeholders o divs irrelevantes.\n"
                    f"7. Si los enlaces están en etiquetas <a> o las imágenes en <img>, asegúrate de extraer correctamente sus atributos.\n"
                    f"8. Si el producto está en oferta, asegúrate de priorizarlo.\n"
                    f"9. Si no hay una sección de ofertas evidente, extrae todos los productos visibles en la página.\n"
                    f"10. Asegúrate de que las URLs extraídas desde <a> y <img> estén completas (absolutas)."
                )
            },
            {
                "role": "user",
                "content": (
                    "Extrae una oferta desde el siguiente HTML. Devuelve solo un objeto JSON con los campos: nombre, precio, imagen (URL absoluta y válida), enlace (URL absoluta y válida). Sin explicaciones. Solo el JSON limpio. HTML: '''{}'''".format(html_block)
                )
            }
        ],
        "temperature": 0.1
    }
    response = requests.post(url, headers=headers, json=data)
    if response.status_code == 200:
        try:
            content = response.json()["choices"][0]["message"]["content"]
            return sanitize_json_response(content)
        except Exception as e:
            print(f"❌ Error procesando JSON desde OpenAI: {e}")
            print(response.text)
            return None
    else:
        print(f"❌ Error al contactar OpenAI: {response.status_code} - {response.text}")
        return None


def wait_for_ajax_content(driver, timeout=10):
    try:
        WebDriverWait(driver, timeout).until(
            lambda d: d.execute_script("return document.readyState") == "complete"
        )
    except:
        pass


def scroll_until_loaded(driver, max_scrolls=10):
    last_height = driver.execute_script("return document.body.scrollHeight")
    for i in range(max_scrolls):
        driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
        time.sleep(2)
        new_height = driver.execute_script("return document.body.scrollHeight")
        print(f"🔄 Scroll #{i + 1} completado")
        if new_height == last_height:
            print("⏹️ No se detectaron más cambios tras el scroll.")
            break
        last_height = new_height


def get_html_blocks(driver):
    html = driver.page_source
    soup = BeautifulSoup(html, "html.parser")
    blocks = soup.find_all("div", class_=re.compile("product|item|card"))
    return [str(block) for block in blocks if block]


def detectar_modo_carga(driver):
    soup = BeautifulSoup(driver.page_source, "html.parser")
    paginacion = soup.find("a", href=re.compile(r'[?&]page=\\d+'))
    if paginacion:
        print("📜 Modo de carga detectado: Paginación")
        return "paginacion"
    print("📜 Modo de carga detectado: Scroll infinito")
    return "scroll"


def run_scraper(url):
    domain = urlparse(url).netloc
    chrome_options = Options()
    chrome_options.add_argument("--headless")
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    driver = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=chrome_options)

    print(f"🌐 Analizando sitio: {url}")
    driver.get(url)
    wait_for_ajax_content(driver)

    modo = detectar_modo_carga(driver)

    paginas = [url]
    if modo == "scroll":
        scroll_until_loaded(driver)
    else:
        for i in range(2, MAX_PAGINAS + 1):
            siguiente_url = f"{url}?page={i}"
            driver.get(siguiente_url)
            wait_for_ajax_content(driver)
            current_html = driver.page_source
            if current_html == "" or "404" in current_html.lower():
                break
            paginas.append(driver.current_url)
            print(f"✅ Página {i} cargada")

    vistos = set()
    ofertas = []
    omitidos = 0
    procesados = 0

    for pagina in paginas:
        driver.get(pagina)
        wait_for_ajax_content(driver)
        scroll_until_loaded(driver) if modo == "scroll" else None
        bloques = get_html_blocks(driver)
        for html_block in tqdm(bloques, desc=f"Analizando {pagina}"):
            if len(html_block) > MAX_HTML_LENGTH:
                omitidos += 1
                print(f"⚠️ Bloque HTML muy grande ({len(html_block)} caracteres). Se omite para evitar errores de tokens.")
                continue

            result = extract_offer_with_openai(html_block, domain)
            if result and all(k in result for k in ("nombre", "precio", "imagen", "enlace")):
                key = f"{result['nombre']}|{result['precio']}"
                if key in vistos:
                    continue
                vistos.add(key)
                ofertas.append({
                    "nombre": result['nombre'],
                    "precio": result['precio'],
                    "imagen": f'<img src="{result["imagen"]}" width="100">',
                    "enlace": f'<a href="{result["enlace"]}" target="_blank">Ver producto</a>'
                })
                procesados += 1
                print(f"✅ Extraído: {result['nombre']} - {result['precio']}")

    driver.quit()

    print(f"📦 Productos extraídos: {procesados}")
    print(f"🚫 Bloques omitidos por tamaño: {omitidos}")

    if ofertas:
        filename = f"ofertas_{domain.replace('.', '_')}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        with open(filename, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=["nombre", "precio", "imagen", "enlace"])
            writer.writeheader()
            writer.writerows(ofertas)
        print(f"✅ Ofertas guardadas en: {filename}")
    else:
        print("⚠️ No se encontraron ofertas válidas.")


if __name__ == "__main__":
    input_url = input("🔗 Ingresa la URL del sitio a analizar: ").strip()
    run_scraper(input_url)










