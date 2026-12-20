import json
import os
import time
import requests
import subprocess
from collections import deque
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import StaleElementReferenceException
import undetected_chromedriver as uc
from bs4 import BeautifulSoup
from urllib.parse import quote

# HEADLESS SERVER DEPENDENCY
from pyvirtualdisplay import Display

from dotenv import load_dotenv
load_dotenv()

os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
os.environ["PULSE_SOURCE"] = "vmic"   # Chrome's mic = virtual mic

TMUX_SESSION = "music"
CALL_BUTTON_SELECTOR = 'div[role="button"][aria-label="Start Voice Call"]'
LEAVE_BUTTON_SELECTOR = 'button[aria-label="Disconnect"]'
CALL_JOIN_SELECTOR = 'button[aria-label="Join Call"]'

ai_memory = [
    {
        "role":"system",
        "content":f"your personality: {os.getenv("persona")}"
    }
];

def getgame(name):
    domain = os.getenv("domain")
    cookie = os.getenv("cookie")
    referer = os.getenv("referer")

    fetchRef = os.getenv("fetchRef")
    fetchDom = os.getenv("fetchDom")

    link = f"{domain}/{quote(name)}"
    print(f"getting {link}")

    try:
        headers = {
            # "Cookie": cookie,
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": fetchRef,
        }

        # res = requests.get(link, headers=headers, timeout=10)
        body = {"url":link}
        res = requests.post(fetchDom, headers=headers, json=body, timeout=15)

        resp = res.json()
        html = resp["html"]

        soup = BeautifulSoup(html, "html.parser")

        links = None

        for div in soup.find_all("div"):
            if div.get_text(strip=True) == "Gofile":
                data = div.get("data-links")

                if data:
                    links = json.loads(data)
                    break

        msg = ""

        for link in links:
            msg += f"[{link['file_name']}]({link['direct_link']})\n"

        return msg;

    except Exception as e:
        return f"something went wrong: {e}. Fetcher success?: {resp["success"]}.\n> Hint: If success then game not exist or mispell"
    
def getrecent():
    referer = os.getenv("referer")

    try:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
            "Accept-Language": "en-US,en;q=0.9",
            "Accept-Encoding": "gzip, deflate",
            "Connection": "keep-alive",
            "Upgrade-Insecure-Requests": "1",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
        }

        res = requests.get(referer, headers=headers, timeout=10)

        # page is windows-1251, give bs4 the raw bytes so it reads the charset itself
        html = res.content

        soup = BeautifulSoup(html, "html.parser")

        games = None

        # "Новинки" (new items) section under the popular games
        for div in soup.find_all("div", class_="title"):
            if div.get_text(strip=True) == "Новинки":
                section = div.find_parent("div", class_="game-rating")

                if section:
                    games = section.select(".games-cont a h3")
                    break

        msg = ""

        for game in games:
            msg += f"{game.get_text(strip=True)}\n"

        return msg;

    except Exception as e:
        return f"something went wrong: {e}.\n> Hint: If type error then the new items section wasnt found"

def prompt(msg):

    while (len(ai_memory) > 20):
        ai_memory.pop(0);

    model = os.getenv("model")
    endpoint = os.getenv("aiEndPoint") 

    ai_memory.append({
        "role": "user",
        "content": msg,
    })
    payload = {
        "model": model,
        "messages": ai_memory,
        "temperature":0.7
    }
    
    try:
        response = requests.post(
            endpoint,
            headers={"Content-Type": "application/json"},
            json=payload
        )
        data = response.json()
        
    except Exception as e:
        print(f"err: {e}")
        return f"err: {e}"

    if data["detail"] == os.getenv("notauth"):
        return "not authenticated"
    
    answer = data["choices"][0]["message"]["content"]
    
    ai_memory.append({
        "role": "assistant",
        "content": answer,
    })

    if len(answer) > 2000:  # max Discord character limit
        answer = f"{answer[:2000 - 3]}..."

    return answer

def send_message(driver, text):
    """Finds Discord's message input box, types the text, and sends Enter."""
    try:
        wait = WebDriverWait(driver, 10)

        # Discord's actual message composer
        input_box = wait.until(
            EC.element_to_be_clickable(
                (By.CSS_SELECTOR, 'div[role="textbox"][data-slate-editor="true"][contenteditable="true"]')
            )
        )

        ActionChains(driver).send_keys(Keys.ESCAPE).perform()
        input_box.click()
        time.sleep(0.2)

        # Type text while preserving newlines as Discord line breaks
        parts = text.split("\n")

        for i, part in enumerate(parts):
            input_box.send_keys(part)

            if i < len(parts) - 1:
                input_box.send_keys(Keys.SHIFT, Keys.ENTER)

        time.sleep(1)

        input_box.send_keys(Keys.ENTER)
        input_box.send_keys(Keys.ENTER)

        print(f"[REPLIED] Sent: {text}")

    except Exception as e:
        print(f"Failed to send message: {e}")

def click_selector(driver, selector):
    try:
        button = WebDriverWait(driver, 5).until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, selector))
        )
        button.click()
        return True
    except Exception as e:
        print(f"Failed to click {selector}: {e}")
        return False

def tmux_keys(*keys):
    subprocess.run(["tmux", "send-keys", "-t", TMUX_SESSION, *keys], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def ensure_tmux():
    if subprocess.run(["tmux", "has-session", "-t", TMUX_SESSION], capture_output=True).returncode != 0:
        subprocess.run(["tmux", "new-session", "-d", "-s", TMUX_SESSION])

def stop_music():
    tmux_keys("q")
    time.sleep(2)
    tmux_keys("C-u")

def play_music(query):
    ensure_tmux()
    stop_music()
    target = query if query.startswith("http") else f"ytdl://ytsearch:{query}"
    tmux_keys("-l", f'music mpv --audio-device=pulse/vsink "{target}"')
    tmux_keys("Enter")
    return f"playing: {query}"

def get_avatar(driver, name):
    name = name.strip().lower()
    members = driver.find_elements(By.CSS_SELECTOR, 'div[role="listitem"][class*="member_"]')

    for member in members:
        try:
            display = member.find_element(By.CSS_SELECTOR, 'span[class*="nameContainer_"] > span').text.strip()
            label = member.find_element(By.CSS_SELECTOR, 'div[role="img"][aria-label]').get_attribute("aria-label")
            username = label.split(",")[0].strip()

            if name in (display.lower(), username.lower()):
                src = member.find_element(By.CSS_SELECTOR, 'img[class*="avatar_"]').get_attribute("src")
                return src.split("?")[0] + "?size=512"
        except Exception:
            continue

    return f"couldn't find {name} in the member list"

def watch_messages(driver):
    wait = WebDriverWait(driver, 15)
    container = wait.until(
        EC.presence_of_element_located((By.CSS_SELECTOR, 'ol[data-list-id="chat-messages"]'))
    )

    # Fixed-size buffer for the last N messages
    # message_buffer = deque(maxlen=max_history)

    SEEN_IDS_FILE = "seen_message_ids.json"
    # Load previously seen message IDs
    try:
        with open(SEEN_IDS_FILE, "r") as f:
            seen_message_ids = list(json.load(f))
        print(f"Loaded {len(seen_message_ids)} previously seen message IDs.")
    except FileNotFoundError:
        seen_message_ids = list()
        print("No previous message ID file found. Starting fresh.")

    last_known_username = "Unknown/System"

    MY_BOT_USERNAME = os.getenv("username")

    print(f"--- Started watching chat ---")

    while True:
        try:
            # Query all list items currently in DOM
            message_items = container.find_elements(By.CSS_SELECTOR, 'li[id^="chat-messages-"]')

            for item in message_items:
                try:
                    msg_id = item.get_attribute("id")
                    
                    if not msg_id or msg_id in seen_message_ids:
                        continue

                    try:
                        article = item.find_element(By.CSS_SELECTOR, 'div[role="article"]')
                    except Exception:
                        continue

                    # Extract Username
                    try:
                        username_elem = article.find_element(By.CSS_SELECTOR, 'span[class*="username_"]')
                        username = username_elem.text.strip()
                        last_known_username = username
                    except Exception:
                        username = last_known_username

                    # Extract Content
                    try:
                        content_elem = article.find_element(By.CSS_SELECTOR, 'div[id^="message-content-"]')
                        content = content_elem.text.strip()
                    except Exception:
                        content = ""

                    payload = {"id": msg_id, "username": username, "content": content}
                    # message_buffer.append(payload)

                    # Mark as seen
                    seen_message_ids.append(msg_id)

                    # Save immediately
                    with open(SEEN_IDS_FILE, "w") as f:
                        if len(seen_message_ids) > 100:
                            seen_message_ids = seen_message_ids[-100:]
                        json.dump(list(seen_message_ids), f)

                    print(f"[NEW] {username}: {content}")

                    # --- AUTO-REPLY LOGIC ---
                    # Ignore messages sent by yourself to avoid infinite reply loops
                    if username != MY_BOT_USERNAME and content:

                        if f"@{MY_BOT_USERNAME.lower()}" in content.lower():
                            send_message(driver,prompt(content))
                        elif (content.lower())[:5] == "/game":
                            gameName = content[6:]
                            send_message(driver, getgame(gameName))

                        elif (content.lower())[:9] == "/recent":
                            send_message(driver, getrecent())

                        elif (content.lower())[:6] == "/image":
                            send_message(driver, f"{os.getenv("api")}{quote(content[7:])}")

                        elif (content.lower())[:6] == "/pfp":
                            send_message(driver, get_avatar(driver, content[7:]))

                        elif "!hello" in content:
                            send_message(driver, f"Hey {username}, what's up?")

                        # tmux music player
                        elif (content.lower())[:5] == "/join":
                            if click_selector(driver, CALL_BUTTON_SELECTOR) or click_selector(driver, CALL_JOIN_SELECTOR):
                                send_message(driver, "joined")

                        elif (content.lower())[:6] == "/leave":
                            stop_music()
                            if click_selector(driver, LEAVE_BUTTON_SELECTOR):
                                send_message(driver, "left")

                        elif (content.lower())[:5] == "/play":
                            send_message(driver, play_music(content[6:]))

                        elif (content.lower())[:5] == "/stop":
                            stop_music()

                        elif (content.lower())[:6] == "/pause":
                            tmux_keys("Space")

                        elif (content.lower())[:5] == "/skip":
                            tmux_keys(">")

                except StaleElementReferenceException:
                    # If Discord DOM updates while iterating, skip gracefully
                    continue

            # Polling interval to reduce CPU utilization
            time.sleep(1)

        except KeyboardInterrupt:
            print("\nStopped watching messages.")
            break
        except Exception as e:
            time.sleep(1)

    return True #list(message_buffer)

def run_with_uc():
    # Retrieve token from environment variables
    # (Looks for DISCORD_USER_TOKEN in your system environment)
    USER_TOKEN = os.getenv("token")
    
    if not USER_TOKEN:
        raise ValueError(
            "Error: DISCORD_USER_TOKEN environment variable is not set. "
            "Please set it before running the script."
        )

    # 1. Fire up the virtual frame buffer monitor
    print("Starting Virtual Display...")
    display = Display(visible=0, size=(1920, 1080))
    display.start()

    driver = None
    try:
        options = uc.ChromeOptions()
        options.add_argument('--disable-gpu')
        options.add_argument('--disable-dev-shm-usage')
        options.add_argument('--headless') # Remove this if you need to debug visually
        #for music player:
        options.add_argument('--use-fake-ui-for-media-stream')
        options.add_argument('--autoplay-policy=no-user-gesture-required')
        options.add_argument('--mute-audio') # required to not hear others in call
        
        driver = uc.Chrome(options=options,version_main=158)

        driver.get('https://discord.com/login')
        time.sleep(3)

        script = """
        (function(token) {
            var iframe = document.createElement('iframe');
            document.body.appendChild(iframe);
            iframe.contentWindow.localStorage.setItem('token', JSON.stringify(token));
            return iframe.contentWindow.localStorage.getItem('token');
        })(arguments[0]);
        """
        driver.execute_script(script, USER_TOKEN); time.sleep(1);

        #disabling discord krisp noise cancellation and any other noise filtering to avoid cutting out.
        patch = """
        var f = document.createElement('iframe'); document.body.appendChild(f);
        var ls = f.contentWindow.localStorage;
        var s = JSON.parse(ls.getItem('MediaEngineStore') || '{}');
        var d = s.default || {};
        d.noiseSuppression = false;
        d.echoCancellation = false;
        d.automaticGainControl = false;
        d.modeOptions = Object.assign(d.modeOptions || {}, {autoThreshold: false, threshold: -100});
        d.noiseCancellation = false;
        d.ncUseKrispjsSettingVersion = 1;
        d.ncUseKrispSettingVersion = 0;
        d.vadUseKrispSettingVersion = 4;
        d.modeOptions.vadUseKrisp = true;
        s.default = d;
        ls.setItem('MediaEngineStore', JSON.stringify(s));
        """
        driver.execute_script(patch); time.sleep(1)

        gc = os.getenv("gc")
        driver.get(f"https://discord.com/channels/@me/{gc}")

        # to debug patch:
        # time.sleep(5)
        # dump = """
        # var f = document.createElement('iframe'); document.body.appendChild(f);
        # return f.contentWindow.localStorage.getItem('MediaEngineStore');
        # """
        # print("MEDIA:", driver.execute_script(dump))
        
        # Start watching live updates
        time.sleep(5);
        watch_messages(driver)

    except Exception as e:
        print(f"An execution crash occurred: {e}")
    
    finally:
        print("Cleaning up resources...")
        if driver:
            try:
                driver.quit()
            except:
                pass
        display.stop()
        print("Teardown finished.")

if __name__ == "__main__":
    run_with_uc()

