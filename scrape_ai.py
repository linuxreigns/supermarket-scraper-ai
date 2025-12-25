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
                    f"Eres un experto en scraping web. Tu tarea es analizar fragmentos HTML y extraer información específica sobre productos o ofertas individuales claramente disponibles para la venta. Debes ser muy selectivo.\n"
                    f"Requisitos del resultado:\n"
                    f"1. Analiza si el HTML representa un producto o servicio individual y comprable. Si no es así, o si es un bloque genérico, un anuncio de categoría, o contenido no comercializable, debes devolver el JSON: {{\"error\": \"not_a_product\"}}.\n"
                    f"2. Si ES un producto individual comprable, devuelve solo un objeto JSON válido con los campos: nombre, precio, imagen (URL absoluta válida), enlace (URL absoluta válida).\n"
                    f"3. No inventes datos, no uses 'example.com', 'localhost' ni enlaces genéricos.\n"
                    f"4. Usa URLs del dominio: {domain}\n"
                    f"5. No agregues texto adicional, explicaciones ni markdown. Solo el JSON limpio (ya sea el del producto o el de error).\n"
                    f"6. Evita extraer datos de placeholders, elementos de navegación, o divs irrelevantes que no representen un producto específico.\n"
                    f"7. Si los enlaces están en etiquetas <a> o las imágenes en <img>, asegúrate de extraer correctamente sus atributos.\n"
                    f"8. Si el producto está en oferta, asegúrate de priorizarlo.\n"
                    f"9. Extrae únicamente productos individuales claramente visibles y detallados en la página. No extraigas información de categorías de productos en general.\n"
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


def extract_offer_with_deepseek(html_block, domain):
    if not DEEPSEEK_API_KEY:
        print("⚠️ DEEPSEEK_API_KEY no configurada.")
        return None

    url = "https://api.deepseek.com/chat/completions"
    headers = {
        **HEADERS,
        "Authorization": f"Bearer {DEEPSEEK_API_KEY}"
    }
    model = "deepseek-chat"  # Assumption, verify if issues occur
    data = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": (
                    f"Eres un experto en scraping web. Tu tarea es analizar fragmentos HTML y extraer información específica sobre productos o ofertas individuales claramente disponibles para la venta. Debes ser muy selectivo.\n"
                    f"Requisitos del resultado:\n"
                    f"1. Analiza si el HTML representa un producto o servicio individual y comprable. Si no es así, o si es un bloque genérico, un anuncio de categoría, o contenido no comercializable, debes devolver el JSON: {{\"error\": \"not_a_product\"}}.\n"
                    f"2. Si ES un producto individual comprable, devuelve solo un objeto JSON válido con los campos: nombre, precio, imagen (URL absoluta válida), enlace (URL absoluta válida).\n"
                    f"3. No inventes datos, no uses 'example.com', 'localhost' ni enlaces genéricos.\n"
                    f"4. Usa URLs del dominio: {domain}\n"
                    f"5. No agregues texto adicional, explicaciones ni markdown. Solo el JSON limpio (ya sea el del producto o el de error).\n"
                    f"6. Evita extraer datos de placeholders, elementos de navegación, o divs irrelevantes que no representen un producto específico.\n"
                    f"7. Si los enlaces están en etiquetas <a> o las imágenes en <img>, asegúrate de extraer correctamente sus atributos.\n"
                    f"8. Si el producto está en oferta, asegúrate de priorizarlo.\n"
                    f"9. Extrae únicamente productos individuales claramente visibles y detallados en la página. No extraigas información de categorías de productos en general.\n"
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
    try:
        response = requests.post(url, headers=headers, json=data, timeout=30)
        if response.status_code == 200:
            try:
                content = response.json()["choices"][0]["message"]["content"]
                return sanitize_json_response(content)
            except Exception as e:
                print(f"❌ Error procesando JSON desde DeepSeek: {e}")
                print(f"Respuesta DeepSeek: {response.text}")
                return None
        else:
            print(f"❌ Error al contactar DeepSeek: {response.status_code} - {response.text}")
            return None
    except requests.exceptions.RequestException as e:
        print(f"❌ Error de conexión con DeepSeek: {e}")
        return None


def validate_product_with_deepseek(product_data, domain):
    if not DEEPSEEK_API_KEY:
        print("⚠️ DEEPSEEK_API_KEY no configurada. Validación omitida.")
        return True # Por defecto, si no hay API key, se considera válido para no bloquear el flujo

    url = "https://api.deepseek.com/chat/completions"
    headers = {
        **HEADERS,
        "Authorization": f"Bearer {DEEPSEEK_API_KEY}"
    }
    model = "deepseek-chat"
    product_data_json_string = json.dumps(product_data)

    prompt_content = (
        f"El siguiente JSON ha sido extraído y se supone que representa un producto o servicio individual y comprable del dominio '{domain}'. Por favor, evalúalo críticamente:\n"
        f"{product_data_json_string}\n\n"
        f"Considera los siguientes puntos con rigurosidad:\n"
        f"1. Campos Esenciales: ¿Están los campos 'nombre', 'precio', 'imagen', y 'enlace' presentes y genuinamente completados con información específica, no con placeholders, contenido genérico o valores que indiquen 'no disponible'?\n"
        f"2. Nombre del Producto: ¿El 'nombre' describe un artículo o servicio específico y distintivo, y no un nombre de categoría, una frase promocional o un título ambiguo?\n"
        f"3. Precio: ¿El 'precio' es claramente visible, numérico, plausible para un producto/servicio, y sugiere una transacción directa (no es cero, 'a consultar', o un rango muy amplio si no es apropiado)?\n"
        f"4. URL de Imagen: ¿La 'imagen' es una URL absoluta funcional que muestra claramente el producto específico mencionado en 'nombre'? ¿Es del dominio '{domain}' o un CDN reconocido y no un ícono genérico o placeholder?\n"
        f"5. URL de Enlace: ¿El 'enlace' es una URL absoluta que dirige a una página de detalles del producto específico dentro del dominio '{domain}', y no a una página de categoría, la home page (a menos que sea un producto único en la home), o una URL irrelevante?\n"
        f"6. Confianza General: Considerando todo lo anterior, ¿tienes una alta confianza de que esto representa un artículo o servicio específico ofrecido para la venta/contratación directa, y no es un bloque informativo, un anuncio de categoría, un elemento de navegación o contenido no comercializable?\n\n"
        f"Responde únicamente con 'YES' si todas las comprobaciones son afirmativas y tienes alta confianza según el punto 6. "
        f"Si alguna comprobación falla o tienes dudas significativas (especialmente sobre el punto 6), responde con 'NO - [Razón breve y específica de la falla, indicando el punto si es posible, ej. NO - El enlace parece ser a una categoría (Punto 5)]'."
    )

    data = {
        "model": model,
        "messages": [
            {"role": "system", "content": "Eres un experto en validación de datos de productos. Tu tarea es determinar si un objeto JSON representa un producto válido y completo."},
            {"role": "user", "content": prompt_content}
        ],
        "temperature": 0.1
    }

    try:
        response = requests.post(url, headers=headers, json=data, timeout=20) # Timeout más corto para validación
        if response.status_code == 200:
            try:
                api_response_text = response.json()["choices"][0]["message"]["content"].strip().upper()
                if api_response_text.startswith("YES"):
                    return True
                else:
                    print(f"ℹ️ Validación DeepSeek NO: {api_response_text}") # Imprime la razón del NO
                    return False
            except (KeyError, IndexError, AttributeError, json.JSONDecodeError) as e:
                print(f"❌ Error procesando respuesta de validación de DeepSeek: {e}")
                print(f"Respuesta DeepSeek: {response.text}")
                return False # Tratar error de parseo como validación fallida
        else:
            print(f"❌ Error al contactar DeepSeek para validación: {response.status_code} - {response.text}")
            return False # Tratar error de API como validación fallida
    except requests.exceptions.RequestException as e:
        print(f"❌ Error de conexión con DeepSeek para validación: {e}")
        return False # Tratar error de conexión como validación fallida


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
    failed_validation_count = 0
    discarded_due_to_missing_price_count = 0

    NON_PRICE_PLACEHOLDERS_UPPER = [
        "", "N/A", "NA", "CONSULTAR", "A CONSULTAR",
        "PRICE UNAVAILABLE", "SOLICITAR PRECIO", "VER PRECIO",
        "PRECIO NO DISPONIBLE"
    ] # Asegúrate que estos estén en mayúsculas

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

            if AI_PROVIDER == "OPENAI":
                result = extract_offer_with_openai(html_block, domain)
            elif AI_PROVIDER == "DEEPSEEK":
                result = extract_offer_with_deepseek(html_block, domain)
            else:
                print(f"⚠️ Proveedor de IA no soportado: {AI_PROVIDER}")
                result = None

            if not result: # Si la extracción falló, no hay nada que procesar
                continue

            # Chequeo programático de precio ANTES de la validación general y de IA
            price_value = result.get('precio')
            if price_value is None or \
               (isinstance(price_value, str) and price_value.strip().upper() in NON_PRICE_PLACEHOLDERS_UPPER) or \
               (isinstance(price_value, (int, float)) and price_value == 0): # Considerar precio 0 como no válido también
                discarded_due_to_missing_price_count += 1
                print(f"🗑️ Producto descartado por falta de precio o precio no válido: {result.get('nombre', 'N/A')} - Precio: '{price_value}'")
                continue

            # Validación de campos esenciales y luego validación por IA (si aplica)
            if all(k in result for k in ("nombre", "precio", "imagen", "enlace")):
                if AI_PROVIDER == "DEEPSEEK":
                    is_valid = validate_product_with_deepseek(result, domain)
                    if not is_valid:
                        failed_validation_count += 1
                        print(f"🚫 Producto no validado por DeepSeek: {result.get('nombre', 'N/A')}")
                        continue # Saltar al siguiente bloque HTML
                # Nota: Aquí se podría añadir un 'elif AI_PROVIDER == "OPENAI":' para llamar a una función de validación de OpenAI si existiera.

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
    print(f"🗑️ Productos descartados por falta de precio (chequeo programático): {discarded_due_to_missing_price_count}")
    if AI_PROVIDER == "DEEPSEEK":
        print(f"🔎 Productos que no pasaron la validación de DeepSeek: {failed_validation_count}")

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










