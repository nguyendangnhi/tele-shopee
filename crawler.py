import os
import subprocess
import sys
import re
import time
import requests
import html
import random
import asyncio
import hashlib
from datetime import datetime
from urllib.parse import urlparse, urlunparse, parse_qs, urlencode
from dotenv import load_dotenv

def get_now():
    return datetime.now().strftime("%H:%M:%S")

def install_and_import(package, import_name=None):
    if import_name is None: import_name = package
    try:
        __import__(import_name)
    except ImportError:
        print(f"[{get_now()}] 📦 Đang cài đặt {package}...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", package])

# Tự động cài đặt thư viện nếu thiếu
install_and_import('telethon')
install_and_import('python-dotenv', 'dotenv')

from telethon import TelegramClient, events
from telethon.sessions import StringSession
from telethon.tl.types import MessageMediaWebPage

# Load biến môi trường từ file .env nếu có (cho local)
load_dotenv()

# --- CẤU HÌNH ---
API_ID = os.getenv('API_ID')
API_HASH = os.getenv('API_HASH')
MA_AFFILIATE = os.getenv('MA_AFFILIATE')
TARGET_GROUP = os.getenv('TARGET_GROUP')
SESSION_STRING = os.getenv('TELE_SESSION')

if not all([API_ID, API_HASH, MA_AFFILIATE, TARGET_GROUP, SESSION_STRING]):
    # Nếu chạy local mà thiếu env thì thử đọc session_key.txt
    session_file = os.path.join(os.path.dirname(__file__), "session_key.txt")
    if os.path.exists(session_file):
        with open(session_file, "r", encoding="utf-8") as f:
            SESSION_STRING = f.read().strip()
    
    # Kiểm tra lại lần nữa sau khi thử đọc file
    missing_vars = []
    if not API_ID: missing_vars.append("API_ID")
    if not API_HASH: missing_vars.append("API_HASH")
    if not MA_AFFILIATE: missing_vars.append("MA_AFFILIATE")
    if not TARGET_GROUP: missing_vars.append("TARGET_GROUP")
    if not SESSION_STRING: missing_vars.append("TELE_SESSION")

    if missing_vars:
        print(f"[{get_now()}] ❌ LỖI: Thiếu biến môi trường ({', '.join(missing_vars)})")
        sys.exit(1)

API_ID = int(API_ID)

# Danh sách các nhóm nguồn (SOURCE_GROUPS) đã đưa vào code
SOURCE_GROUPS = [
    'nghiensandealshopee', 'daohai_nghienshopee', 'shopeegicungre', 'nghienlazada90', 'hoisanmagiamgianghienshopeelaz',
    'sansaleshopee2', 'thanhsansaleshopeelazada', 'sansalehouse', 'ghiensansalee', 'nhomsansaledienthoai', 'sansaleshopida'
]

MIN_POST_INTERVAL = 60 # Giây
HISTORY_FILE = os.path.join(os.path.dirname(__file__), "posted_history.txt")
POST_HISTORY = set()
MAX_HISTORY_SIZE = 200
last_post_time = 0
post_lock = asyncio.Lock()

# Tải lịch sử từ file nếu có
if os.path.exists(HISTORY_FILE):
    try:
        with open(HISTORY_FILE, "r") as f:
            POST_HISTORY = set(line.strip() for line in f if line.strip())
    except: pass

def save_history():
    try:
        with open(HISTORY_FILE, "w") as f:
            # Chỉ lưu 200 bản ghi gần nhất
            history_list = list(POST_HISTORY)
            for h in history_list[-MAX_HISTORY_SIZE:]:
                f.write(f"{h}\n")
    except: pass

# Lấy session
SESSION_STRING = os.getenv('TELE_SESSION')
if not SESSION_STRING:
    session_file = os.path.join(os.path.dirname(__file__), "session_key.txt")
    if os.path.exists(session_file):
        with open(session_file, "r", encoding="utf-8") as f:
            SESSION_STRING = f.read().strip()

if not SESSION_STRING:
    print(f"[{get_now()}] ❌ LỖI: Không tìm thấy TELE_SESSION")
    sys.exit(1)

client = TelegramClient(StringSession(SESSION_STRING), API_ID, API_HASH)

def clean_shopee_url(url):
    try:
        if not url: return url
        # 1. Xóa khoảng trắng dư thừa và phần fragment (#)
        url = url.strip().split('#')[0]
        parsed = urlparse(url)
        path = parsed.path
        
        # 2. KIỂM TRA NẾU LÀ LINK SẢN PHẨM: Xóa sạch query để an toàn 100%
        # Định dạng sản phẩm Shopee thường có '-i.123.456' hoặc '/123/456'
        is_product = re.search(r'-i\.\d+\.\d+', path) or re.search(r'/\d+/\d+', path)
        
        if is_product:
            # Trả về URL chỉ có scheme, netloc và path (Không có dấu ? và rác)
            return urlunparse(parsed._replace(query='', fragment=''))

        # 3. NẾU LÀ LINK KHÁC (Flash Sale, Campaign, Search): Lọc tham số rác
        qs = parse_qs(parsed.query)
        new_qs = {}
        # Danh sách đen các tham số gây lỗi hoặc rác (bao gồm dsrn và mobile)
        blacklist = [
            'mobile', 'dsrn', 'smtt', 'sp_atk', 'utm_', 'aff_', 'mmp_', 
            'uls_', 'gads_', 'is_af_', 'credential_token', 'd_id', 
            'exp_group', 'pid', 'c', 'version', 'shareplatform', 'ftv'
        ]
        
        for k, v in qs.items():
            # Xóa nếu khóa nằm trong blacklist hoặc bắt đầu bằng các tiền tố rác
            is_bad = any(k.lower().startswith(p) for p in blacklist) or k.lower() in blacklist
            if not is_bad:
                new_qs[k] = v
        
        new_query = urlencode(new_qs, doseq=True)
        clean_url = urlunparse(parsed._replace(query=new_query, fragment=''))
        
        return clean_url.rstrip('?&')
    except:
        return url

def convert_shopee_link(url_goc, session):
    try:
        # 1. Nhận diện link Shopee
        is_shopee = any(domain in url_goc for domain in ['shopee.vn', 'shope.ee', 's.shopee.vn', 'shp.ee', 'vn.shp.ee'])
        if not is_shopee:
            return None, None
        
        # 2. Xóa ngay nếu là link lồng nhau hoặc link affiliate cũ
        nested_indicators = ['shareplatform', 'universal-link', 'an_redir', 'aff_click_id', 'smtt', 'sp_atk']
        if any(ind in url_goc for ind in nested_indicators):
            return None, None

        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,webp,*/*;q=0.8',
        }
        
        # 3. Giải mã link
        res = session.get(url_goc, timeout=15, allow_redirects=True, headers=headers)
        if res.status_code != 200:
            return None, None

        final_url = res.url

        # 4. Kiểm tra link chết và chặn link rác
        # Chặn tuyệt đối link Game, Hoàn xu (vì thường xuyên lỗi 404 trên PC và hết hạn nhanh)
        if 'games.shopee.vn' in final_url or "error_page" in final_url or "shopee.vn/m/error" in final_url:
            return None, None

        base_path = final_url.split('?')[0].strip('/')
        if base_path in ["https://shopee.vn", "https://shopee.vn/search", "https://shopee.vn/all_categories", "https://shopee.vn/m", "https://shopee.vn/m/vouchers-shopee"]:
            return None, None

        content_low = res.text[:20000].lower()
        dead_indicators = ["sản phẩm không tồn tại", "sp_not_found", "sản phẩm đã bị xóa", "đã bị ẩn", "404", "không tìm thấy trang", "oops!!", "something is missing"]
        
        # Xóa bỏ ngoại lệ 'games.shopee.vn' để bot kiểm tra cả link game/hoàn xu
        if any(ind in content_low for ind in dead_indicators):
            return None, None

        # 5. Làm sạch & Gắn mã (Dùng quote_plus để an toàn tuyệt đối cho URL)
        cleaned_url = clean_shopee_url(final_url)
        encoded_origin = requests.utils.quote(cleaned_url, safe='')

        # Tạo link affiliate mới
        aff_link = f"https://s.shopee.vn/an_redir?origin_link={encoded_origin}&affiliate_id={MA_AFFILIATE}&sub_id=tele"

        return aff_link, cleaned_url
    except:
        return None, None

@client.on(events.NewMessage(chats=SOURCE_GROUPS))
async def handler(event):
    global last_post_time, POST_HISTORY
    chat_title = event.chat.title if hasattr(event.chat, 'title') else "Nhóm ẩn danh"
    if not event.message.text: return

    text = event.message.text
    all_links = re.findall(r'(https?://[^\s]+)', text)
    if not all_links: return

    cleaned_links_for_hash = []
    has_shopee = False
    
    loop = asyncio.get_event_loop()
    link_map = {}
    with requests.Session() as session:
        unique_links = sorted(list(set(all_links)), key=len, reverse=True)
        for link in unique_links:
            aff_link, cleaned = await loop.run_in_executor(None, convert_shopee_link, link, session)
            link_map[link] = (aff_link, cleaned)
            if aff_link:
                has_shopee = True
                if cleaned: cleaned_links_for_hash.append(cleaned)

    if not has_shopee: return

    # Xử lý theo từng dòng
    lines = text.split('\n')
    processed_lines = []
    for l in lines:
        line_links = [lnk for lnk in unique_links if lnk in l]
        if not line_links:
            processed_lines.append(l)
            continue

        # Kiểm tra xem dòng này có link "ngon" không
        has_good = any(link_map[lnk][0] is not None for lnk in line_links)
        if has_good:
            temp_line = l
            for lnk in line_links:
                aff_link, _ = link_map[lnk]
                if aff_link:
                    temp_line = temp_line.replace(lnk, aff_link)
                else:
                    # Xóa link rác và dấu : ở phía trước nếu có
                    temp_line = re.sub(r'[:\s-]*' + re.escape(lnk), '', temp_line).strip()
            processed_lines.append(temp_line)
        else:
            # Xóa cả dòng nếu toàn link rác/link chết
            continue

    new_text = "\n".join(processed_lines)

    async with post_lock:
        # Kiểm tra nếu tin nhắn đã quá cũ (trên 30 phút) thì bỏ qua
        msg_time = event.message.date.timestamp()
        if time.time() - msg_time > 1800:
            print(f"[{get_now()}] ⏭️ Bỏ qua tin quá cũ từ {chat_title}")
            return

        fingerprint = hashlib.md5("".join(sorted(cleaned_links_for_hash)).encode()).hexdigest()
        if fingerprint in POST_HISTORY:
            print(f"[{get_now()}] ⏭️ Bỏ qua tin trùng từ {chat_title}")
            return

        POST_HISTORY.add(fingerprint)
        save_history()

        if len(POST_HISTORY) > MAX_HISTORY_SIZE:
            POST_HISTORY.remove(next(iter(POST_HISTORY)))

        # 3. GIÃN CÁCH
        now_ts = time.time()
        elapsed = now_ts - last_post_time
        if elapsed < MIN_POST_INTERVAL:
            wait_time = int(MIN_POST_INTERVAL - elapsed)
            print(f"[{get_now()}] ⏳ Đợi {wait_time}s...")
            await asyncio.sleep(wait_time)

        # 4. DỌN DẸP THƯƠNG HIỆU & ĐĂNG
        new_text = re.sub(r'(?i)Daohai', 'Săn Sale', new_text)
        new_text = re.sub(r'(?i)Nghiện Shopee', 'Deal Ngon DN', new_text)
        new_text = re.sub(r'(?i)Shopee Gì Cũng Rẻ', 'Săn Sale', new_text)
        new_text = re.sub(r'(?i)Săn Sale Shopee', 'Săn Sale', new_text)
        new_text = re.sub(r'(?i)Thanh Săn Sale', 'Deal Ngon DN', new_text)
        new_text = re.sub(r'(?i)Săn Sale House', 'Săn Sale', new_text)
        new_text = re.sub(r'(?i)Ghiền Săn Sale', 'Săn Sale', new_text)
        new_text = re.sub(r'(?i)Săn Sale Điện Thoại', 'Săn Sale', new_text)
        new_text = re.sub(r'(?i)Shop Ida', 'Săn Sale', new_text)
        new_text = re.sub(r'\n\s*\n', '\n\n', new_text).strip()

        media = event.message.media
        if isinstance(media, MessageMediaWebPage): media = None

        try:
            # Gửi tin nhắn (Xử lý giới hạn Caption 1024 ký tự và Message 4096 ký tự)
            if media and len(new_text) > 1000:
                # Trường hợp có Media và Text dài: Gửi Media trước, sau đó Reply bằng Text
                msg = await client.send_message(TARGET_GROUP, file=media)
                
                if len(new_text) <= 4000:
                    await client.send_message(TARGET_GROUP, new_text, reply_to=msg.id)
                else:
                    # Nếu text siêu dài (>4000) thì tiếp tục chia nhỏ
                    parts = []
                    curr = ""
                    for l in new_text.split('\n'):
                        if len(curr) + len(l) + 1 > 4000:
                            parts.append(curr.strip()); curr = l + "\n"
                        else: curr += l + "\n"
                    if curr: parts.append(curr.strip())
                    for p_text in parts:
                        await client.send_message(TARGET_GROUP, p_text, reply_to=msg.id)
            else:
                # Trường hợp Text ngắn hoặc không có Media: Gửi như bình thường
                if len(new_text) <= 4000:
                    await client.send_message(TARGET_GROUP, new_text, file=media)
                else:
                    parts = []
                    curr = ""
                    for l in new_text.split('\n'):
                        if len(curr) + len(l) + 1 > 4000:
                            parts.append(curr.strip()); curr = l + "\n"
                        else: curr += l + "\n"
                    if curr: parts.append(curr.strip())
                    for i, p_text in enumerate(parts):
                        # Chỉ đính kèm media vào phần đầu tiên
                        await client.send_message(TARGET_GROUP, p_text, file=(media if i == 0 else None))

            last_post_time = time.time()
            print(f"[{get_now()}] ✅ Đăng bài thành công từ {chat_title}")
        except Exception as e:
            print(f"[{get_now()}] ❌ Lỗi gửi tin: {e}")

async def warmup_history():
    """Tự động đọc lịch sử từ nhóm mục tiêu để tránh đăng trùng sau khi restart"""
    global POST_HISTORY
    print(f"[{get_now()}] 🔄 Đang nạp lịch sử từ {TARGET_GROUP}...")
    try:
        async for message in client.iter_messages(TARGET_GROUP, limit=100):
            if not message.text: continue
            # Tìm các link affiliate đã đăng (định dạng an_redir)
            links = re.findall(r'origin_link=([^&]+)', message.text)
            if links:
                cleaned_links = []
                for l in links:
                    # Giải mã link từ origin_link param
                    orig = requests.utils.unquote(l)
                    cleaned_links.append(orig)

                if cleaned_links:
                    fingerprint = hashlib.md5("".join(sorted(cleaned_links)).encode()).hexdigest()
                    POST_HISTORY.add(fingerprint)
        print(f"[{get_now()}] ✅ Đã nạp {len(POST_HISTORY)} deal cũ vào bộ nhớ chống trùng.")
    except Exception as e:
        print(f"[{get_now()}] ⚠️ Không thể nạp lịch sử cũ: {e}")

async def main():
    print(f"🚀 BOT ĐANG CHẠY (Lọc link rác + GitHub Mode)...")
    await client.start()

    # Nạp lịch sử trước khi bắt đầu xử lý tin nhắn mới
    await warmup_history()

    await client.run_until_disconnected()

if __name__ == '__main__':
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
