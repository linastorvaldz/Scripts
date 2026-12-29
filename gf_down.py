import re
from hashlib import sha256
import shutil
import subprocess
from time import time
from urllib.parse import urlparse
import requests

API_BASE = "https://api.gofile.io"
WEBSITE_TOKEN_SUFFIX = "12af056dacea0b"


def extract_content_id(gofile_url: str) -> str:
  """Ambil ID konten dari URL Gofile (misalnya https://gofile.io/d/abc123)."""
  parsed = urlparse(gofile_url.strip())
  match = re.search(r"/d/([A-Za-z0-9_-]+)", parsed.path)
  if match:
    return match.group(1)
  raise ValueError("Format URL Gofile tidak valid. Contoh: https://gofile.io/d/xxxxxx")


def generate_website_token(user_agent: str, account_token: str) -> str:
  """Buat X-Website-Token dinamis dengan algoritma yang dipakai Gofile."""
  time_slot = int(time()) // 14400
  raw = f"{user_agent}::en-US::{account_token}::{time_slot}::{WEBSITE_TOKEN_SUFFIX}"
  return sha256(raw.encode()).hexdigest()


def response_json(response: requests.Response) -> dict:
  """Parse JSON, dan laporkan HTTP error bila respons bukan JSON."""
  try:
    return response.json()
  except ValueError:
    response.raise_for_status()
    raise RuntimeError("Respons API Gofile bukan JSON yang valid")


def get_gofile_download_links(gofile_url: str) -> list[dict]:
  content_id = extract_content_id(gofile_url)
  session = requests.Session()
  session.headers.update({
      "User-Agent": "Mozilla/5.0",
      "Origin": "https://gofile.io",
      "Referer": "https://gofile.io/",
      "Accept": "*/*",
      "X-BL": "en-US",
  })

  # Buat website token untuk permintaan pembuatan akun guest.
  website_token = generate_website_token(session.headers["User-Agent"], "")
  account_resp = session.post(
      f"{API_BASE}/accounts",
      json={},
      headers={"X-Website-Token": website_token},
      timeout=15,
  )
  account_resp.raise_for_status()
  account_data = response_json(account_resp)
  if account_data.get("status") != "ok":
    raise RuntimeError(f"Gagal mendapatkan token akun: {account_data}")

  token = account_data.get("data", {}).get("token")
  if not token:
    raise RuntimeError(f"Token akun tidak ada pada respons Gofile: {account_data}")

  session.cookies.set("accountToken", token)
  api_url = f"{API_BASE}/contents/{content_id}"
  auth_headers = {
      "Authorization": f"Bearer {token}",
      "X-Website-Token": generate_website_token(session.headers["User-Agent"], token),
      "X-BL": "en-US",
  }
  content_resp = session.get(
      api_url,
      params={"cache": "true", "sortField": "createTime", "sortDirection": "1"},
      headers=auth_headers,
      timeout=15,
  )
  content_json = response_json(content_resp)
  if content_resp.status_code >= 400:
    content_resp.raise_for_status()

  if content_json.get("status") != "ok":
    if content_json.get("status") == "error-notPremium":
      raise RuntimeError(
          "Gofile menolak daftar isi: endpoint /contents memerlukan akun Premium."
      )
    raise RuntimeError(
        "Gagal mengambil data konten (mungkin privat, memerlukan password, "
        f"atau sudah kedaluwarsa): {content_json}"
    )

  data = content_json.get("data", {})
  children = data.get("children", {})
  results = []
  for item in children.values():
    if item.get("type") == "file":
      results.append({
          "name": item.get("name"),
          "size_bytes": item.get("size"),
          "link": item.get("link"),
          "token": token,
      })
  return results


def download_with_aria2(files: list[dict], token: str) -> None:
  """Unduh setiap file memakai aria2c dengan opsi dari dlwaria2.sh."""
  aria2c = shutil.which("aria2c")
  if not aria2c:
    raise RuntimeError("aria2c tidak ditemukan. Instal aria2 lalu coba lagi.")

  for item in files:
    print(f"Mengunduh: {item.get('name') or item['link']}")
    command = [
        aria2c,
        "--continue=true",
        f"--header=Cookie: accountToken={token}",
        "--header=Referer: https://gofile.io/",
        "--header=User-Agent: Mozilla/5.0",
        "-x", "16",
        "-s", "16",
        item["link"],
    ]
    subprocess.run(command, check=True)


if __name__ == "__main__":
  url = input("Masukkan URL Gofile (contoh: https://gofile.io/d/xxxxxx): ").strip()
  try:
    files = get_gofile_download_links(url)
    if not files:
      print("Tidak ada file ditemukan pada tautan tersebut.")
    else:
      for f in files:
        print(f"Nama File : {f['name']}")
        print(f"Ukuran    : {f['size_bytes']} bytes")
        print(f"Link      : {f['link']}")
        print("-" * 40)
      download_with_aria2(files, files[0]["token"])
  except requests.HTTPError as e:
    response = e.response
    details = response.text[:500] if response is not None else str(e)
    print(f"Terjadi kesalahan HTTP: {e}\nDetail: {details}")
  except subprocess.CalledProcessError as e:
    print(f"aria2c gagal dengan kode keluar {e.returncode}.")
  except Exception as e:
    print(f"Terjadi kesalahan: {e}")
