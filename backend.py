import ctypes
import hashlib
import http.server
import json
import os
import secrets
import shutil
import smtplib
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import webbrowser
import winreg
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Any

import psutil


def _bundle_root() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


def _load_config() -> dict[str, str]:
    cfg_path = _bundle_root() / "config.json"
    try:
        return json.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception:
        return {"app_version": "1.0.0", "github_repo": ""}


def _parse_ver(v: str) -> tuple[int, ...]:
    nums = []
    for part in v.lstrip("vV").split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        nums.append(int(digits) if digits else 0)
    return tuple(nums)


def is_admin() -> bool:
    """Check whether the current process has Windows Administrator privileges."""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin() -> dict[str, Any]:
    """Prompt UAC to relaunch the application with Administrator privileges."""
    if is_admin():
        return {"ok": True, "already_admin": True}
    try:
        if getattr(sys, "frozen", False):
            rc = ctypes.windll.shell32.ShellExecuteW(
                None, "runas", sys.executable, "", str(Path(sys.executable).parent), 1
            )
        else:
            script = str(Path(__file__).resolve().parent / "app.py")
            params = f'"{script}"'
            rc = ctypes.windll.shell32.ShellExecuteW(
                None, "runas", sys.executable, params, str(Path(script).parent), 1
            )
        if rc > 32:
            return {"ok": True, "relaunching": True}
        return {"ok": False, "error": f"UAC recusado ou falhou (código {rc})."}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _run_ps(command: str, timeout: int = 15) -> tuple[int, str, str]:
    """Run a PowerShell command silently without opening a console window."""
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = 0
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
        capture_output=True,
        text=True,
        timeout=timeout,
        startupinfo=startupinfo,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def _read_reg(root: int, subkey: str, name: str, default: Any = None) -> Any:
    """Read a Windows Registry value safely without modifying anything."""
    try:
        with winreg.OpenKey(root, subkey, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, name)
            return val
    except OSError:
        return default


def _write_reg_dword(root: int, subkey: str, name: str, value: int) -> tuple[bool, str]:
    """Write a DWORD value to Windows Registry (creates subkey if needed)."""
    try:
        with winreg.CreateKeyEx(root, subkey, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, int(value))
        return True, "OK"
    except PermissionError:
        return False, "Permissão negada. Execute o AZOTIMIZER como Administrador."
    except OSError as exc:
        return False, str(exc)


def _measure_ping(host: str = "1.1.1.1", port: int = 53, timeout: float = 1.2) -> int | None:
    """Measure TCP latency in milliseconds to a DNS server (non-intrusive)."""
    try:
        start = time.perf_counter()
        with socket.create_connection((host, port), timeout=timeout):
            elapsed = (time.perf_counter() - start) * 1000
        return max(1, round(elapsed))
    except OSError:
        return None


def _dir_size_mb(path: Path) -> float:
    """Calculate total size of files in a directory in MB (best-effort)."""
    total = 0
    try:
        if not path.exists():
            return 0.0
        for entry in path.rglob("*"):
            if entry.is_file():
                try:
                    total += entry.stat().st_size
                except OSError:
                    pass
    except OSError:
        pass
    return round(total / (1024 * 1024), 1)


class AzotimizerAPI:
    """PyWebView JS-to-Python API for AZOTIMIZER."""

    def __init__(self) -> None:
        self._window = None
        # Prime psutil cpu_percent so first reading is accurate
        psutil.cpu_percent(interval=None)
        self._last_disk_io = psutil.disk_io_counters()
        self._last_disk_time = time.perf_counter()

    def attach_window(self, window: Any) -> None:
        self._window = window

    # ---- Window Controls ----
    def minimize_window(self) -> None:
        if self._window:
            self._window.minimize()

    def toggle_maximize(self) -> None:
        if self._window:
            self._window.toggle_fullscreen()

    def close_window(self) -> None:
        if self._window:
            self._window.destroy()

    def _data_dir(self) -> Path:
        d = Path(os.environ.get("APPDATA", Path.home())) / "AZOTIMIZER"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _users_file(self) -> Path:
        return self._data_dir() / "users.json"

    def _session_file(self) -> Path:
        return self._data_dir() / "session.json"

    def _hash_password(self, password: str, salt_hex: str | None = None) -> tuple[str, str]:
        salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000)
        return salt.hex(), dk.hex()

    def _is_app_admin_email(self, email: str) -> bool:
        cfg = _load_config()
        admins = [str(e).strip().lower() for e in cfg.get("admin_emails", []) if str(e).strip()]
        if admins:
            return email.strip().lower() in admins
        # If admin_emails is not yet locked, the first registered user acts as admin
        uf = self._users_file()
        if uf.exists():
            try:
                users = json.loads(uf.read_text(encoding="utf-8"))
                first_email = next(iter(users.keys()), "")
                return email.strip().lower() == first_email.lower()
            except Exception:
                pass
        return False

    # ---- Authentication (Email/Password + Google OAuth 2.0) ----
    def get_auth_session(self) -> dict[str, Any]:
        """Return currently signed-in user session if present."""
        sf = self._session_file()
        if sf.exists():
            try:
                user = json.loads(sf.read_text(encoding="utf-8"))
                if user and user.get("email"):
                    user["is_app_admin"] = self._is_app_admin_email(user["email"])
                    return {"ok": True, "authenticated": True, "user": user}
            except Exception:
                pass
        return {"ok": True, "authenticated": False, "user": None}

    def _send_welcome_email(self, name: str, to_email: str) -> tuple[bool, str]:
        """Send a styled Red & Black HTML welcome email via SMTP if configured."""
        cfg = _load_config()
        local_smtp = self._data_dir() / "smtp_config.json"
        if local_smtp.exists():
            try:
                cfg = {**cfg, **json.loads(local_smtp.read_text(encoding="utf-8"))}
            except Exception:
                pass

        smtp_host = (cfg.get("smtp_host") or "smtp.gmail.com").strip()
        smtp_port = int(cfg.get("smtp_port") or 587)
        smtp_user = (cfg.get("smtp_user") or "").strip()
        smtp_pass = (cfg.get("smtp_password") or "").strip()
        if not smtp_user or not smtp_pass:
            return False, "SMTP não configurado"

        html_body = f"""<!DOCTYPE html>
<html lang="pt-BR">
<body style="margin:0;padding:0;background:#070709;font-family:'Segoe UI',Arial,sans-serif;color:#f4f4f5;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background:#070709;padding:32px 16px;">
    <tr>
      <td align="center">
        <table width="540" cellpadding="0" cellspacing="0" style="background:#121218;border:1px solid #7f1d1d;border-radius:16px;overflow:hidden;">
          <tr>
            <td align="center" style="background:linear-gradient(135deg,#450a0a,#121218);padding:28px 24px;border-bottom:1px solid #dc2626;">
              <div style="font-size:28px;font-weight:900;letter-spacing:6px;color:#ff3b3b;">AZOTIMIZER</div>
              <div style="font-size:11px;letter-spacing:2px;color:#fca5a5;margin-top:6px;">MOTOR DE OTIMIZAÇÃO • BEM-VINDO</div>
            </td>
          </tr>
          <tr>
            <td style="padding:28px 28px 22px;">
              <h2 style="margin:0 0 12px;color:#ffffff;font-size:20px;">Olá, {name}!</h2>
              <p style="margin:0 0 14px;color:#d4d4d8;font-size:14px;line-height:1.6;">
                Sua conta no <strong style="color:#ff3b3b;">AZOTIMIZER</strong> foi criada com sucesso!
              </p>
              <p style="margin:0 0 20px;color:#a1a1aa;font-size:13px;line-height:1.6;">
                Volte para o aplicativo e entre usando o seu e-mail <strong style="color:#ffffff;">{to_email}</strong> e sua senha cadastrada para liberar o painel completo de desempenho, telemetria ao vivo e otimizações.
              </p>
              <div style="background:#09090d;border:1px solid #27272a;border-radius:10px;padding:14px 16px;font-size:12px;color:#fca5a5;">
                100% Gratuito • Modo Seguro • Controle Total do seu PC
              </div>
            </td>
          </tr>
          <tr>
            <td align="center" style="padding:16px 24px;background:#09090d;color:#71717a;font-size:11px;border-top:1px solid #1f1f27;">
              AZOTIMIZER • Mensagem automática de boas-vindas
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""

        msg = MIMEMultipart("alternative")
        msg["Subject"] = "Bem-vindo ao AZOTIMIZER — Conta criada com sucesso!"
        msg["From"] = f"AZOTIMIZER <{smtp_user}>"
        msg["To"] = to_email
        msg.attach(MIMEText(f"Olá {name}, sua conta no AZOTIMIZER ({to_email}) foi criada com sucesso! Volte ao app e faça login.", "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))

        try:
            with smtplib.SMTP(smtp_host, smtp_port, timeout=12) as server:
                server.starttls()
                server.login(smtp_user, smtp_pass)
                server.sendmail(smtp_user, [to_email], msg.as_string())
            return True, "E-mail enviado"
        except Exception as exc:
            return False, str(exc)

    def register_account(self, name: str, email: str, password: str) -> dict[str, Any]:
        name = (name or "").strip()
        email = (email or "").strip().lower()
        if not name or not email or "@" not in email:
            return {"ok": False, "error": "Informe um nome e um e-mail válido."}
        if len(password or "") < 6:
            return {"ok": False, "error": "A senha deve ter pelo menos 6 caracteres."}

        uf = self._users_file()
        users: dict[str, Any] = {}
        if uf.exists():
            try:
                users = json.loads(uf.read_text(encoding="utf-8"))
            except Exception:
                users = {}

        if email in users:
            return {"ok": False, "error": "Já existe uma conta cadastrada com este e-mail."}

        salt, pw_hash = self._hash_password(password)
        users[email] = {
            "name": name,
            "email": email,
            "salt": salt,
            "pw_hash": pw_hash,
            "provider": "local",
        }
        uf.write_text(json.dumps(users, indent=2, ensure_ascii=False), encoding="utf-8")

        email_sent, email_note = self._send_welcome_email(name, email)
        return {
            "ok": True,
            "created": True,
            "email": email,
            "email_sent": email_sent,
            "email_note": email_note,
            "message": (
                "Conta criada com sucesso! Enviamos um e-mail de confirmação. Faça login para entrar."
                if email_sent
                else "Conta criada com sucesso! Faça login abaixo para entrar."
            ),
        }

    def login_account(self, email: str, password: str) -> dict[str, Any]:
        email = (email or "").strip().lower()
        uf = self._users_file()
        if not uf.exists():
            return {"ok": False, "error": "Nenhuma conta encontrada. Crie uma conta primeiro."}
        try:
            users = json.loads(uf.read_text(encoding="utf-8"))
        except Exception:
            users = {}

        record = users.get(email)
        if not record:
            return {"ok": False, "error": "E-mail não cadastrado."}
        _, pw_hash = self._hash_password(password or "", record.get("salt"))
        if not secrets.compare_digest(pw_hash, record.get("pw_hash", "")):
            return {"ok": False, "error": "Senha incorreta."}

        session_user = {
            "name": record["name"],
            "email": email,
            "provider": "local",
            "is_app_admin": self._is_app_admin_email(email),
        }
        self._session_file().write_text(json.dumps(session_user, indent=2, ensure_ascii=False), encoding="utf-8")
        return {"ok": True, "user": session_user}

    def login_with_google(self) -> dict[str, Any]:
        """Run Google OAuth 2.0 loopback flow using Desktop Client ID from config.json."""
        cfg = _load_config()
        client_id = (cfg.get("google_client_id") or "").strip()
        client_secret = (cfg.get("google_client_secret") or "").strip()
        if not client_id:
            return {
                "ok": False,
                "error": "Google OAuth não configurado: adicione 'google_client_id' no config.json (Google Cloud Console > Tipo: App para computador).",
            }

        auth_result: dict[str, Any] = {}

        class CallbackHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                parsed = urllib.parse.urlparse(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                if "code" in qs:
                    auth_result["code"] = qs["code"][0]
                    body = b"<h2>Login concluido no AZOTIMIZER! Pode fechar esta aba.</h2>"
                else:
                    auth_result["error"] = qs.get("error", ["Acesso negado"])[0]
                    body = b"<h2>Login cancelado.</h2>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: Any) -> None:
                return

        server = http.server.HTTPServer(("127.0.0.1", 0), CallbackHandler)
        port = server.server_address[1]
        redirect_uri = f"http://127.0.0.1:{port}/callback"
        state = secrets.token_urlsafe(16)

        params = urllib.parse.urlencode(
            {
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": "openid email profile",
                "state": state,
                "prompt": "select_account",
            }
        )
        webbrowser.open(f"https://accounts.google.com/o/oauth2/v2/auth?{params}")
        server.timeout = 120
        server.handle_request()
        server.server_close()

        if "code" not in auth_result:
            return {"ok": False, "error": auth_result.get("error", "Login com Google cancelado ou expirou.")}

        token_data = {
            "code": auth_result["code"],
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        }
        if client_secret:
            token_data["client_secret"] = client_secret

        req = urllib.request.Request(
            "https://oauth2.googleapis.com/token",
            data=urllib.parse.urlencode(token_data).encode("utf-8"),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            tokens = json.loads(resp.read().decode("utf-8"))

        info_req = urllib.request.Request(
            "https://www.googleapis.com/oauth2/v3/userinfo",
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
        )
        with urllib.request.urlopen(info_req, timeout=15) as resp:
            profile = json.loads(resp.read().decode("utf-8"))

        session_user = {
            "name": profile.get("name") or profile.get("email", "Usuário Google"),
            "email": profile.get("email", ""),
            "picture": profile.get("picture", ""),
            "provider": "google",
            "is_app_admin": self._is_app_admin_email(profile.get("email", "")),
        }
        self._session_file().write_text(json.dumps(session_user, indent=2, ensure_ascii=False), encoding="utf-8")
        return {"ok": True, "user": session_user}

    def logout_account(self) -> dict[str, Any]:
        sf = self._session_file()
        if sf.exists():
            sf.unlink()
        return {"ok": True}

    # ---- Admin Fleet / Installed PCs ----
    def report_device_checkin(self, overview: dict[str, Any] | None = None) -> dict[str, Any]:
        """Record this PC locally and optionally sync to Supabase if configured."""
        import platform

        sess = self.get_auth_session()
        user_email = (sess.get("user") or {}).get("email", "visitante")
        cfg = _load_config()
        ov = overview or self.get_system_overview()
        device = {
            "hostname": platform.node(),
            "user_email": user_email,
            "os": ov.get("os", ""),
            "cpu": ov.get("cpu_name", ""),
            "gpu": f"{ov.get('gpu_name', '')} ({ov.get('gpu_vram_gb', '?')} GB)",
            "ram_gb": ov.get("ram_total_gb", 0),
            "score": ov.get("score", 0),
            "app_version": cfg.get("app_version", "1.0.2"),
            "last_seen": time.strftime("%d/%m/%Y %H:%M:%S"),
        }

        fleet_file = self._data_dir() / "fleet_cache.json"
        fleet: dict[str, Any] = {}
        if fleet_file.exists():
            try:
                fleet = json.loads(fleet_file.read_text(encoding="utf-8"))
            except Exception:
                fleet = {}
        fleet[device["hostname"]] = device
        fleet_file.write_text(json.dumps(fleet, indent=2, ensure_ascii=False), encoding="utf-8")

        sb_url = (cfg.get("supabase_url") or "").strip().rstrip("/")
        sb_key = (cfg.get("supabase_anon_key") or "").strip()
        if sb_url and sb_key:
            try:
                req = urllib.request.Request(
                    f"{sb_url}/rest/v1/azotimizer_devices?on_conflict=hostname",
                    data=json.dumps(device).encode("utf-8"),
                    method="POST",
                    headers={
                        "apikey": sb_key,
                        "Authorization": f"Bearer {sb_key}",
                        "Content-Type": "application/json",
                        "Prefer": "resolution=merge-duplicates",
                    },
                )
                urllib.request.urlopen(req, timeout=5).read()
            except Exception:
                pass
        return {"ok": True, "device": device}

    def get_admin_devices(self) -> dict[str, Any]:
        """Return all installed PCs (requires app admin account)."""
        sess = self.get_auth_session()
        user = sess.get("user") or {}
        if not user.get("is_app_admin"):
            return {"ok": False, "error": "Acesso restrito ao Administrador do AZOTIMIZER.", "devices": []}

        cfg = _load_config()
        sb_url = (cfg.get("supabase_url") or "").strip().rstrip("/")
        sb_key = (cfg.get("supabase_anon_key") or "").strip()
        if sb_url and sb_key:
            try:
                req = urllib.request.Request(
                    f"{sb_url}/rest/v1/azotimizer_devices?select=*&order=last_seen.desc",
                    headers={"apikey": sb_key, "Authorization": f"Bearer {sb_key}"},
                )
                with urllib.request.urlopen(req, timeout=6) as resp:
                    rows = json.loads(resp.read().decode("utf-8"))
                return {"ok": True, "cloud_connected": True, "devices": rows}
            except Exception as exc:
                return {"ok": False, "cloud_connected": False, "error": str(exc), "devices": []}

        fleet_file = self._data_dir() / "fleet_cache.json"
        devices: list[Any] = []
        if fleet_file.exists():
            try:
                devices = list(json.loads(fleet_file.read_text(encoding="utf-8")).values())
            except Exception:
                devices = []
        return {"ok": True, "cloud_connected": False, "devices": devices}

    # ---- Admin & System Info ----
    def get_app_status(self) -> dict[str, Any]:
        cfg = _load_config()
        return {
            "app_name": "AZOTIMIZER",
            "version": cfg.get("app_version", "1.0.0"),
            "github_repo": cfg.get("github_repo", ""),
            "is_admin": is_admin(),
            "edition": "GRÁTIS • COMPLETO",
        }

    def check_for_updates(self) -> dict[str, Any]:
        """Check GitHub Releases for a newer AZOTIMIZER.exe version."""
        cfg = _load_config()
        repo = (cfg.get("github_repo") or "").strip()
        current_ver = cfg.get("app_version", "1.0.0")
        if not repo:
            return {"ok": True, "has_update": False, "reason": "repo_not_configured"}

        url = f"https://api.github.com/repos/{repo}/releases/latest"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "AZOTIMIZER-Updater"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            latest_tag = str(data.get("tag_name", ""))
            if not latest_tag or _parse_ver(latest_tag) <= _parse_ver(current_ver):
                return {"ok": True, "has_update": False, "current_version": current_ver}

            exe_url = None
            for asset in data.get("assets", []):
                if str(asset.get("name", "")).lower().endswith(".exe"):
                    exe_url = asset.get("browser_download_url")
                    break
            if not exe_url:
                return {"ok": True, "has_update": False, "reason": "no_exe_asset"}

            return {
                "ok": True,
                "has_update": True,
                "latest_version": latest_tag.lstrip("vV"),
                "download_url": exe_url,
            }
        except Exception as exc:
            return {"ok": False, "has_update": False, "error": str(exc)}

    def install_update(self, download_url: str) -> dict[str, Any]:
        """Download new AZOTIMIZER.exe and swap it cleanly via detached PowerShell."""
        if not getattr(sys, "frozen", False):
            return {"ok": False, "error": "Auto-update só funciona no executável compilado (.exe)."}
        try:
            import base64

            temp_dir = Path(os.environ.get("TEMP", "."))
            new_exe = temp_dir / "AZOTIMIZER_update.exe"
            req = urllib.request.Request(download_url, headers={"User-Agent": "AZOTIMIZER-Updater"})
            with urllib.request.urlopen(req, timeout=90) as resp, open(new_exe, "wb") as f:
                shutil.copyfileobj(resp, f)

            current_exe = Path(sys.executable)
            log_file = temp_dir / "azotimizer_update.log"
            ps_file = temp_dir / "azotimizer_swap.ps1"
            ps_script = (
                f'$ErrorActionPreference = "Continue"\n'
                f'$exeName = [System.IO.Path]::GetFileNameWithoutExtension("{current_exe}")\n'
                f'for ($w = 0; $w -lt 30; $w++) {{\n'
                f'  if (-not (Get-Process -Name $exeName -ErrorAction SilentlyContinue)) {{ break }}\n'
                f'  Start-Sleep -Milliseconds 300\n'
                f'}}\n'
                f'Start-Sleep -Milliseconds 500\n'
                f'$copied = $false\n'
                f'for ($i = 0; $i -lt 25; $i++) {{\n'
                f'  try {{\n'
                f'    Copy-Item -LiteralPath "{new_exe}" -Destination "{current_exe}" -Force -ErrorAction Stop\n'
                f'    $copied = $true\n'
                f'    break\n'
                f'  }} catch {{\n'
                f'    $_ | Out-File -FilePath "{log_file}" -Append\n'
                f'    Start-Sleep -Milliseconds 400\n'
                f'  }}\n'
                f'}}\n'
                f'if ($copied) {{\n'
                f'  Remove-Item -LiteralPath "{new_exe}" -Force -ErrorAction SilentlyContinue\n'
                f'  Remove-Item Env:_PYI_* -ErrorAction SilentlyContinue\n'
                f'  Start-Process -FilePath "{current_exe}"\n'
                f'}}\n'
                f'Remove-Item -LiteralPath "{ps_file}" -Force -ErrorAction SilentlyContinue\n'
            )
            ps_file.write_text(ps_script, encoding="utf-8-sig")
            ctypes.windll.shell32.ShellExecuteW(
                None,
                "open",
                "powershell.exe",
                f'-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{ps_file}"',
                str(temp_dir),
                0,
            )
            if self._window:
                self._window.destroy()
            os._exit(0)
        except Exception as exc:
            return {"ok": False, "error": f"Falha ao atualizar: {exc}"}

    def request_admin(self) -> dict[str, Any]:
        res = relaunch_as_admin()
        if res.get("ok") and res.get("relaunching") and self._window:
            self._window.destroy()
        return res

    def get_live_telemetry(self) -> dict[str, Any]:
        """Return live CPU, GPU, RAM, Disk C:, per-drive disks (D:, E:, ...), and Ping."""
        cpu = round(psutil.cpu_percent(interval=None), 1)
        mem = psutil.virtual_memory()
        mem_used_gb = round(mem.used / (1024**3), 1)
        mem_total_gb = round(mem.total / (1024**3), 1)
        mem_pct = round(mem.percent, 1)

        # Estimate disk throughput activity percentage
        now = time.perf_counter()
        dt = max(0.1, now - self._last_disk_time)
        current_io = psutil.disk_io_counters()
        disk_pct = 0.0
        disk_mbps = 0.0
        if current_io and self._last_disk_io:
            delta_bytes = (
                (current_io.read_bytes - self._last_disk_io.read_bytes)
                + (current_io.write_bytes - self._last_disk_io.write_bytes)
            )
            disk_mbps = max(0.0, round((delta_bytes / dt) / (1024 * 1024), 1))
            disk_pct = min(100.0, round((disk_mbps / 150.0) * 100.0, 1))
        self._last_disk_io = current_io
        self._last_disk_time = now

        # Live GPU 3D utilization + per-drive (D:, E:, F:, G:...) activity
        _, perf_json, _ = _run_ps(
            r"""
            $gpuPct = 0
            try {
              $g = Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine -ErrorAction Stop | Where-Object { $_.Name -match 'engtype_3D' } | Measure-Object -Property UtilizationPercentage -Sum
              if ($g -and $g.Sum -ne $null) { $gpuPct = [math]::Min(100, [math]::Round($g.Sum, 1)) }
            } catch {}
            $drives = @(Get-CimInstance Win32_PerfFormattedData_PerfDisk_LogicalDisk -ErrorAction SilentlyContinue | Where-Object { $_.Name -match '^[A-Z]:$' -and $_.Name -ne 'C:' } | ForEach-Object {
              $letter = $_.Name.TrimEnd(':')
              $drv = Get-PSDrive -Name $letter -ErrorAction SilentlyContinue
              $freeGb = if ($drv -and $drv.Free -ne $null) { [math]::Round($drv.Free / 1GB, 1) } else { $null }
              $totGb = if ($drv -and $drv.Free -ne $null -and $drv.Used -ne $null) { [math]::Round(($drv.Free + $drv.Used) / 1GB, 1) } else { $null }
              [PSCustomObject]@{
                name = $_.Name
                pct = [math]::Min(100, [int]$_.PercentDiskTime)
                mbps = [math]::Round(($_.DiskBytesPersec / 1MB), 1)
                free_gb = $freeGb
                total_gb = $totGb
              }
            })
            [PSCustomObject]@{ gpu_pct = $gpuPct; extra_disks = $drives } | ConvertTo-Json -Compress -Depth 4
            """,
            timeout=5,
        )
        try:
            perf = json.loads(perf_json) if perf_json else {}
        except Exception:
            perf = {}
        extra_disks = perf.get("extra_disks") or []
        if isinstance(extra_disks, dict):
            extra_disks = [extra_disks]

        ping_ms = _measure_ping()
        return {
            "cpu": cpu,
            "gpu_pct": perf.get("gpu_pct", 0),
            "mem_pct": mem_pct,
            "mem_used_gb": mem_used_gb,
            "mem_total_gb": mem_total_gb,
            "disk_pct": disk_pct,
            "disk_mbps": disk_mbps,
            "extra_disks": extra_disks,
            "ping_ms": ping_ms,
        }

    def get_system_overview(self) -> dict[str, Any]:
        """Read-only scan of Windows hardware, tweaks state, and performance score."""
        import platform

        mem = psutil.virtual_memory()
        disk_c = psutil.disk_usage("C:\\")
        power_rc, power_out, _ = _run_ps("powercfg /getactivescheme")
        active_power = power_out if power_rc == 0 else "Desconhecido"
        is_high_perf = any(
            token in active_power.lower()
            for token in [
                "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c",
                "e9a42b02-d5df-448d-aa00-03f14749eb61",
                "alto desempenho",
                "high performance",
                "ultimate performance",
                "desempenho máximo",
                "ultra performance",
            ]
        )

        cpu_name = str(
            _read_reg(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
                "ProcessorNameString",
                "Processador",
            )
        ).strip()
        _, hw_json, _ = _run_ps(
            r"""
            $gpu = Get-CimInstance Win32_VideoController | Select-Object -First 1 Name, AdapterRAM, DriverVersion
            $qwMem = (Get-ItemProperty "HKLM:\SYSTEM\ControlSet001\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0*" -ErrorAction SilentlyContinue | Where-Object { $_."HardwareInformation.qwMemorySize" -gt 0 } | Select-Object -First 1 -ExpandProperty "HardwareInformation.qwMemorySize")
            $vramBytes = if ($qwMem) { $qwMem } else { $gpu.AdapterRAM }
            $ramSticks = @(Get-CimInstance Win32_PhysicalMemory)
            $ramSpeed = ($ramSticks | Select-Object -First 1 -ExpandProperty Speed)
            $board = Get-CimInstance Win32_BaseBoard | Select-Object -First 1 Manufacturer, Product
            $diskModel = (Get-CimInstance Win32_DiskDrive | Select-Object -First 1 -ExpandProperty Model)
            $net = (Get-NetAdapter | Where-Object {$_.Status -eq 'Up' -and -not $_.Virtual} | Select-Object -First 1 -ExpandProperty InterfaceDescription)
            if (-not $net) { $net = (Get-NetAdapter | Where-Object {$_.Status -eq 'Up'} | Select-Object -First 1 -ExpandProperty InterfaceDescription) }
            $osCap = (Get-CimInstance Win32_OperatingSystem | Select-Object -First 1 -ExpandProperty Caption)
            [PSCustomObject]@{
              gpu_name = $gpu.Name
              gpu_vram_gb = if ($vramBytes) { [math]::Round($vramBytes / 1GB, 1) } else { $null }
              gpu_driver = $gpu.DriverVersion
              ram_speed = $ramSpeed
              ram_slots = $ramSticks.Count
              board = ("$($board.Manufacturer) $($board.Product)").Trim()
              disk_model = $diskModel
              net_adapter = $net
              os_caption = $osCap
            } | ConvertTo-Json -Compress
            """,
            timeout=10,
        )
        import json

        try:
            hw = json.loads(hw_json) if hw_json else {}
        except Exception:
            hw = {}

        gpu_name = (hw.get("gpu_name") or "GPU Padrão").strip()
        cpu_freq = psutil.cpu_freq()
        cpu_ghz = round(cpu_freq.max / 1000, 2) if cpu_freq and cpu_freq.max else None

        # Read tweak states (purely read-only)
        game_mode = _read_reg(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\GameBar", "AllowAutoGameMode", 1) == 1
        game_dvr_off = _read_reg(winreg.HKEY_CURRENT_USER, r"System\GameConfigStore", "GameDVR_Enabled", 1) == 0
        hags_on = _read_reg(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers", "HwSchMode", 1) == 2
        telemetry_off = _read_reg(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\Microsoft\Windows\DataCollection", "AllowTelemetry", 1) == 0
        ads_off = _read_reg(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo", "Enabled", 1) == 0
        bing_off = _read_reg(winreg.HKEY_CURRENT_USER, r"Software\Policies\Microsoft\Windows\Explorer", "DisableSearchBoxSuggestions", 0) == 1
        net_throttling_off = _read_reg(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile",
            "NetworkThrottlingIndex",
            10,
        ) == 0xFFFFFFFF
        sys_resp_0 = _read_reg(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile",
            "SystemResponsiveness",
            20,
        ) == 0
        menu_delay_fast = _read_reg(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop", "MenuShowDelay", "400") in ("0", "10", 0, 10)

        temp_mb = _dir_size_mb(Path(os.environ.get("TEMP", "")))
        ping_ms = _measure_ping()

        # Compute realistic score 0..100
        score = 35
        if is_high_perf:
            score += 12
        if game_mode:
            score += 6
        if game_dvr_off:
            score += 8
        if hags_on:
            score += 8
        if telemetry_off:
            score += 7
        if ads_off:
            score += 4
        if net_throttling_off:
            score += 7
        if sys_resp_0:
            score += 5
        if temp_mb < 300:
            score += 5
        if mem.percent < 70:
            score += 3
        score = min(100, score)

        # Radar profile axes (0..100)
        radar = {
            "CPU": 90 if is_high_perf else 58,
            "RAM": max(30, min(98, round(100 - mem.percent + 25))),
            "GPU": (60 + (20 if hags_on else 0) + (20 if game_dvr_off else 0)),
            "Rede": (65 + (20 if net_throttling_off else 0) + (15 if (ping_ms and ping_ms < 40) else 0)),
            "Privacidade": (40 + (30 if telemetry_off else 0) + (15 if ads_off else 0) + (15 if bing_off else 0)),
            "Disco": 92 if temp_mb < 250 else (72 if temp_mb < 1000 else 48),
        }

        return {
            "os": hw.get("os_caption") or f"{platform.system()} {platform.release()}",
            "cpu_name": cpu_name,
            "cpu_ghz": cpu_ghz,
            "gpu_name": gpu_name,
            "gpu_vram_gb": hw.get("gpu_vram_gb"),
            "gpu_driver": hw.get("gpu_driver"),
            "ram_speed": hw.get("ram_speed"),
            "ram_slots": hw.get("ram_slots"),
            "board": hw.get("board") or "Desconhecida",
            "disk_model": hw.get("disk_model") or "Disco Local (C:)",
            "net_adapter": hw.get("net_adapter") or "Adaptador de Rede",
            "cpu_cores": psutil.cpu_count(logical=False) or 0,
            "cpu_threads": psutil.cpu_count(logical=True) or 0,
            "ram_total_gb": round(mem.total / (1024**3), 1),
            "disk_free_gb": round(disk_c.free / (1024**3), 1),
            "disk_total_gb": round(disk_c.total / (1024**3), 1),
            "temp_mb": temp_mb,
            "active_power": active_power,
            "score": score,
            "radar": radar,
            "tweaks": {
                "high_perf_power": is_high_perf,
                "game_mode": game_mode,
                "game_dvr_off": game_dvr_off,
                "hags_on": hags_on,
                "telemetry_off": telemetry_off,
                "ads_off": ads_off,
                "bing_off": bing_off,
                "net_throttling_off": net_throttling_off,
                "sys_resp_0": sys_resp_0,
                "menu_delay_fast": menu_delay_fast,
            },
        }

    # ---- Safe Executable Actions (Only run when user clicks!) ----
    def free_ram(self) -> dict[str, Any]:
        """Trim working sets of running user processes without closing any apps."""
        before = psutil.virtual_memory().used
        trimmed = 0
        psapi = ctypes.windll.psapi
        kernel32 = ctypes.windll.kernel32
        PROCESS_SET_QUOTA = 0x0100
        PROCESS_QUERY_INFORMATION = 0x0400

        for proc in psutil.process_iter(["pid", "name"]):
            try:
                pid = proc.info["pid"]
                if pid <= 4:
                    continue
                handle = kernel32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_QUERY_INFORMATION, False, pid)
                if handle:
                    try:
                        if psapi.EmptyWorkingSet(handle):
                            trimmed += 1
                    finally:
                        kernel32.CloseHandle(handle)
            except Exception:
                continue

        time.sleep(0.3)
        after = psutil.virtual_memory().used
        freed_mb = max(0.0, round((before - after) / (1024 * 1024), 1))
        return {
            "ok": True,
            "trimmed_processes": trimmed,
            "freed_mb": freed_mb,
            "message": f"Memória otimizada! {freed_mb} MB liberados em {trimmed} processos sem fechar nenhum aplicativo.",
        }

    def clean_temp_files(self) -> dict[str, Any]:
        """Remove temporary files from user %TEMP% and Windows Temp (if admin)."""
        targets = [Path(os.environ.get("TEMP", ""))]
        if is_admin():
            targets.append(Path(r"C:\Windows\Temp"))

        removed_files = 0
        freed_bytes = 0
        for folder in targets:
            if not folder.exists():
                continue
            for item in list(folder.iterdir()):
                try:
                    if item.is_file() or item.is_symlink():
                        size = item.stat().st_size
                        item.unlink()
                        removed_files += 1
                        freed_bytes += size
                    elif item.is_dir():
                        size = sum(f.stat().st_size for f in item.rglob("*") if f.is_file())
                        shutil.rmtree(item, ignore_errors=False)
                        removed_files += 1
                        freed_bytes += size
                except OSError:
                    continue

        freed_mb = round(freed_bytes / (1024 * 1024), 1)
        return {
            "ok": True,
            "removed_items": removed_files,
            "freed_mb": freed_mb,
            "message": f"Limpeza concluída: {removed_files} itens removidos ({freed_mb} MB liberados).",
        }

    # ---- Installed Games & Hardware FPS Estimator ----
    def _detect_installed_game_names(self) -> list[str]:
        """Scan Windows Uninstall Registry, Steam manifests, Epic manifests, and Riot folder."""
        found: list[str] = []
        reg_paths = [
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        ]
        for root, path in reg_paths:
            try:
                with winreg.OpenKey(root, path, 0, winreg.KEY_READ) as key:
                    i = 0
                    while True:
                        try:
                            sub_name = winreg.EnumKey(key, i)
                            i += 1
                            with winreg.OpenKey(key, sub_name, 0, winreg.KEY_READ) as sub:
                                try:
                                    dn, _ = winreg.QueryValueEx(sub, "DisplayName")
                                    if dn:
                                        found.append(str(dn))
                                except OSError:
                                    pass
                        except OSError:
                            break
            except OSError:
                continue

        # Epic Games manifests
        epic_dir = Path(r"C:\ProgramData\Epic\EpicGamesLauncher\Data\Manifests")
        if epic_dir.exists():
            for item in epic_dir.glob("*.item"):
                try:
                    data = json.loads(item.read_text(encoding="utf-8", errors="ignore"))
                    if data.get("DisplayName"):
                        found.append(str(data["DisplayName"]))
                except Exception:
                    pass

        # Steam default + common library folders
        steam_apps = [
            Path(r"C:\Program Files (x86)\Steam\steamapps"),
            Path(r"D:\SteamLibrary\steamapps"),
            Path(r"E:\SteamLibrary\steamapps"),
        ]
        for sa in steam_apps:
            if sa.exists():
                for acf in sa.glob("appmanifest_*.acf"):
                    try:
                        txt = acf.read_text(encoding="utf-8", errors="ignore")
                        for line in txt.splitlines():
                            if '"name"' in line:
                                parts = line.split('"')
                                if len(parts) >= 4:
                                    found.append(parts[3])
                                break
                    except Exception:
                        pass

        # Riot Games folder
        riot_dir = Path(r"C:\Riot Games")
        if riot_dir.exists():
            for sub in riot_dir.iterdir():
                if sub.is_dir():
                    found.append(sub.name)

        return found

    def _hardware_tier_multipliers(self, ov: dict[str, Any]) -> tuple[float, float]:
        """Return (gpu_mult, cpu_mult) normalized around 1.0 = RX 580 / Ryzen 5 5600 class."""
        gpu = (ov.get("gpu_name") or "").lower()
        cpu = (ov.get("cpu_name") or "").lower()
        vram = float(ov.get("gpu_vram_gb") or 4)
        cores = int(ov.get("cpu_cores") or 4)

        gpu_mult = 0.85
        if any(k in gpu for k in ["4090", "4080", "7900 xtx", "7900 xt"]):
            gpu_mult = 2.6
        elif any(k in gpu for k in ["4070", "3080", "3090", "7800 xt", "6800 xt"]):
            gpu_mult = 2.05
        elif any(k in gpu for k in ["4060", "3070", "3060 ti", "6700 xt", "7700 xt"]):
            gpu_mult = 1.65
        elif any(k in gpu for k in ["3060", "2070", "2060", "6600", "1080", "5700"]):
            gpu_mult = 1.35
        elif any(k in gpu for k in ["rx 580", "rx 570", "1660", "1650", "1060", "rx 590"]):
            gpu_mult = 1.0
        elif any(k in gpu for k in ["1050", "rx 560", "rx 550", "gt 1030"]):
            gpu_mult = 0.65
        elif any(k in gpu for k in ["uhd", "iris", "vega", "radeon(tm) graphics"]):
            gpu_mult = 0.42
        elif vram >= 8:
            gpu_mult = 1.15

        cpu_mult = 0.85
        if any(k in cpu for k in ["7800x3d", "9800x3d", "14900", "13900", "14700", "13700"]):
            cpu_mult = 1.45
        elif any(k in cpu for k in ["5600", "5700", "5800", "7600", "12400", "12600", "13400", "13600"]):
            cpu_mult = 1.05
        elif any(k in cpu for k in ["3600", "3700", "10400", "11400", "11600"]):
            cpu_mult = 0.92
        elif cores >= 8:
            cpu_mult = 1.1
        elif cores <= 4:
            cpu_mult = 0.72

        return gpu_mult, cpu_mult

    def get_games_fps_estimate(self, preset: str = "1080p_comp") -> dict[str, Any]:
        """Return installed status and hardware-calibrated FPS expectations for top PC games."""
        ov = self.get_system_overview()
        installed_names = self._detect_installed_game_names()
        installed_blob = " | ".join(installed_names).lower()

        gpu_mult, cpu_mult = self._hardware_tier_multipliers(ov)
        preset_factor = {"1080p_comp": 1.0, "1080p_high": 0.74, "1440p_high": 0.56}.get(preset, 1.0)
        tweaks = ov.get("tweaks", {})
        tweak_bonus = 1.0 + (0.04 if tweaks.get("high_perf_power") else 0) + (0.03 if tweaks.get("game_dvr_off") else 0)

        catalog = [
            {"name": "VALORANT", "keys": ["valorant"], "genre": "FPS Tático", "base_fps": 255, "cpu_weight": 0.7},
            {"name": "Counter-Strike 2", "keys": ["counter-strike 2", "cs2"], "genre": "FPS Competitivo", "base_fps": 165, "cpu_weight": 0.55},
            {"name": "League of Legends", "keys": ["league of legends"], "genre": "MOBA", "base_fps": 230, "cpu_weight": 0.75},
            {"name": "Fortnite", "keys": ["fortnite"], "genre": "Battle Royale", "base_fps": 175, "cpu_weight": 0.45},
            {"name": "GTA V / FiveM", "keys": ["grand theft auto v", "gta v", "fivem"], "genre": "Ação / RP", "base_fps": 102, "cpu_weight": 0.4},
            {"name": "Apex Legends", "keys": ["apex legends"], "genre": "Battle Royale", "base_fps": 125, "cpu_weight": 0.35},
            {"name": "Call of Duty: Warzone", "keys": ["call of duty", "warzone"], "genre": "Battle Royale", "base_fps": 76, "cpu_weight": 0.35},
            {"name": "Minecraft", "keys": ["minecraft"], "genre": "Sandbox", "base_fps": 240, "cpu_weight": 0.75},
            {"name": "Rocket League", "keys": ["rocket league"], "genre": "Esporte", "base_fps": 245, "cpu_weight": 0.45},
            {"name": "Rainbow Six Siege", "keys": ["rainbow six"], "genre": "FPS Tático", "base_fps": 160, "cpu_weight": 0.4},
            {"name": "Roblox", "keys": ["roblox"], "genre": "Plataforma", "base_fps": 140, "cpu_weight": 0.65},
            {"name": "Red Dead Redemption 2", "keys": ["red dead redemption 2"], "genre": "Mundo Aberto", "base_fps": 62, "cpu_weight": 0.25},
        ]

        results = []
        for g in catalog:
            is_inst = any(k in installed_blob for k in g["keys"])
            cw = g["cpu_weight"]
            combined = (cpu_mult * cw) + (gpu_mult * (1.0 - cw))
            mid_fps = max(24, round(g["base_fps"] * combined * preset_factor * tweak_bonus))
            min_fps = max(18, round(mid_fps * 0.86))
            max_fps = round(mid_fps * 1.12)
            rating = "Excelente" if mid_fps >= 144 else ("Fluido" if mid_fps >= 60 else "Jogável")
            results.append(
                {
                    "name": g["name"],
                    "genre": g["genre"],
                    "installed": is_inst,
                    "fps_avg": mid_fps,
                    "fps_range": f"{min_fps} – {max_fps} FPS",
                    "rating": rating,
                }
            )

        # Put installed games first, then by FPS
        results.sort(key=lambda x: (not x["installed"], -x["fps_avg"]))
        return {
            "ok": True,
            "preset": preset,
            "hardware_summary": f"{ov.get('cpu_name')} • {ov.get('gpu_name')} ({ov.get('gpu_vram_gb', '?')} GB) • {ov.get('ram_total_gb')} GB RAM",
            "installed_count": sum(1 for r in results if r["installed"]),
            "games": results,
        }

    def optimize_network(self, dns_mode: str = "cloudflare") -> dict[str, Any]:
        """Flush DNS and optionally set Cloudflare (1.1.1.1), Google (8.8.8.8), or DHCP DNS."""
        if not is_admin():
            return {"ok": False, "error": "Necessário executar como Administrador para alterar DNS e rede."}

        _run_ps("ipconfig /flushdns")
        if dns_mode == "cloudflare":
            cmd = 'Get-NetAdapter | Where-Object {$_.Status -eq "Up"} | Set-DnsClientServerAddress -ServerAddresses ("1.1.1.1","1.0.0.1")'
            label = "Cloudflare (1.1.1.1)"
        elif dns_mode == "google":
            cmd = 'Get-NetAdapter | Where-Object {$_.Status -eq "Up"} | Set-DnsClientServerAddress -ServerAddresses ("8.8.8.8","8.8.4.4")'
            label = "Google (8.8.8.8)"
        elif dns_mode == "quad9":
            cmd = 'Get-NetAdapter | Where-Object {$_.Status -eq "Up"} | Set-DnsClientServerAddress -ServerAddresses ("9.9.9.9","149.112.112.112")'
            label = "Quad9 (9.9.9.9)"
        elif dns_mode == "opendns":
            cmd = 'Get-NetAdapter | Where-Object {$_.Status -eq "Up"} | Set-DnsClientServerAddress -ServerAddresses ("208.67.222.222","208.67.220.220")'
            label = "OpenDNS (208.67.222.222)"
        else:
            cmd = 'Get-NetAdapter | Where-Object {$_.Status -eq "Up"} | Set-DnsClientServerAddress -ResetServerAddresses'
            label = "Automático (DHCP)"

        rc, _, err = _run_ps(cmd)
        if rc != 0:
            return {"ok": False, "error": err or "Falha ao configurar DNS."}
        return {"ok": True, "message": f"Cache DNS limpo e DNS definido para {label}."}

    def benchmark_dns(self) -> dict[str, Any]:
        """Measure real latency (ms) to major public DNS providers."""
        providers = [
            {"id": "cloudflare", "name": "Cloudflare", "ip": "1.1.1.1"},
            {"id": "google", "name": "Google", "ip": "8.8.8.8"},
            {"id": "quad9", "name": "Quad9", "ip": "9.9.9.9"},
            {"id": "opendns", "name": "OpenDNS", "ip": "208.67.222.222"},
        ]
        results = []
        for p in providers:
            samples = [ms for _ in range(2) if (ms := _measure_ping(p["ip"], 53, 1.0)) is not None]
            avg_ms = round(sum(samples) / len(samples)) if samples else None
            results.append({**p, "ping_ms": avg_ms})
        valid = [r for r in results if r["ping_ms"] is not None]
        best_id = min(valid, key=lambda x: x["ping_ms"])["id"] if valid else None
        return {"ok": True, "results": results, "best_id": best_id}

    def repair_network(self) -> dict[str, Any]:
        """Flush DNS cache and reset Winsock catalog (requires Admin)."""
        if not is_admin():
            return {"ok": False, "error": "Execute como Administrador para reparar o Winsock."}
        _run_ps("ipconfig /flushdns; netsh winsock reset")
        return {"ok": True, "message": "Cache DNS limpo e Winsock redefinido! Recomenda-se reiniciar se necessário."}

    def apply_profile(self, profile_id: str) -> dict[str, Any]:
        """Apply a full 1-click optimization profile and return before/after score."""
        before_ov = self.get_system_overview()
        score_before = before_ov.get("score", 0)

        profiles = {
            "gaming": {
                "high_perf_power": True,
                "sys_resp_0": True,
                "menu_delay_fast": True,
                "game_mode": True,
                "game_dvr_off": True,
                "hags_on": True,
                "net_throttling_off": True,
                "telemetry_off": True,
                "ads_off": True,
                "bing_off": True,
            },
            "work": {
                "high_perf_power": False,
                "sys_resp_0": False,
                "menu_delay_fast": True,
                "game_mode": True,
                "game_dvr_off": True,
                "hags_on": False,
                "net_throttling_off": True,
                "telemetry_off": True,
                "ads_off": True,
                "bing_off": True,
            },
            "default": {
                "high_perf_power": False,
                "sys_resp_0": False,
                "menu_delay_fast": False,
                "game_mode": True,
                "game_dvr_off": False,
                "hags_on": False,
                "net_throttling_off": False,
                "telemetry_off": False,
                "ads_off": False,
                "bing_off": False,
            },
        }
        plan = profiles.get(profile_id)
        if not plan:
            return {"ok": False, "error": "Perfil desconhecido."}

        applied = 0
        errors = []
        for tw_id, val in plan.items():
            r = self.apply_tweak(tw_id, val)
            if r.get("ok"):
                applied += 1
            elif r.get("error"):
                errors.append(r["error"])

        freed_mb = 0.0
        if profile_id == "gaming":
            ram_res = self.free_ram()
            freed_mb = float(ram_res.get("freed_mb") or 0.0)

        after_ov = self.get_system_overview()
        score_after = after_ov.get("score", 0)
        return {
            "ok": applied > 0,
            "profile": profile_id,
            "applied": applied,
            "score_before": score_before,
            "score_after": score_after,
            "freed_mb": freed_mb,
            "error": errors[0] if (applied == 0 and errors) else None,
            "message": f"Perfil aplicado ({applied} ajustes)! Nota: {score_before} → {score_after}/100"
            + (f" • {freed_mb} MB RAM liberados" if freed_mb > 0 else ""),
        }

    def get_health_sensors(self) -> dict[str, Any]:
        """Read real CPU/GPU temperature (when exposed by OS/drivers) and SSD health."""
        _, out, _ = _run_ps(
            r"""
            $cpuTemp = $null
            try {
              $tz = Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature -ErrorAction Stop | Select-Object -First 1
              if ($tz -and $tz.CurrentTemperature) {
                $cpuTemp = [math]::Round(($tz.CurrentTemperature / 10) - 273.15, 1)
              }
            } catch {}

            $gpuTemp = $null
            if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
              try {
                $nv = (nvidia-smi --query-gpu=temperature.gpu --format=csv,noheader,nounits | Select-Object -First 1)
                if ($nv) { $gpuTemp = [int]$nv }
              } catch {}
            }

            $disk = Get-PhysicalDisk | Select-Object -First 1 FriendlyName, MediaType, HealthStatus, OperationalStatus
            $vol = Get-PSDrive C
            $freePct = [math]::Round(($vol.Free / ($vol.Free + $vol.Used)) * 100, 1)
            [PSCustomObject]@{
              cpu_temp_c = $cpuTemp
              gpu_temp_c = $gpuTemp
              disk_name = $disk.FriendlyName
              disk_type = [string]$disk.MediaType
              disk_health = [string]$disk.HealthStatus
              disk_free_pct = $freePct
            } | ConvertTo-Json -Compress
            """,
            timeout=8,
        )
        try:
            data = json.loads(out) if out else {}
        except Exception:
            data = {}
        return {"ok": True, **data}

    def apply_tweak(self, tweak_id: str, enable: bool) -> dict[str, Any]:
        """Apply or revert a single Windows optimization tweak."""
        if tweak_id == "high_perf_power":
            guid = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c" if enable else "381b4222-f694-41f0-9685-ff5bb260df2e"
            rc, _, err = _run_ps(f"powercfg /setactive {guid}")
            if rc != 0:
                return {"ok": False, "error": err or "Falha ao alterar plano de energia."}
            return {"ok": True, "message": "Plano de energia atualizado."}

        if tweak_id == "game_mode":
            ok, msg = _write_reg_dword(
                winreg.HKEY_CURRENT_USER, r"Software\Microsoft\GameBar", "AllowAutoGameMode", 1 if enable else 0
            )
            return {"ok": ok, "message": "Modo de Jogo atualizado." if ok else msg, "error": None if ok else msg}

        if tweak_id == "game_dvr_off":
            val = 0 if enable else 1
            ok1, msg1 = _write_reg_dword(winreg.HKEY_CURRENT_USER, r"System\GameConfigStore", "GameDVR_Enabled", val)
            ok2, msg2 = _write_reg_dword(
                winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\GameDVR", "AppCaptureEnabled", val
            )
            ok = ok1 and ok2
            return {"ok": ok, "message": "Xbox Game DVR atualizado." if ok else (msg1 or msg2), "error": None if ok else (msg1 or msg2)}

        if tweak_id == "hags_on":
            ok, msg = _write_reg_dword(
                winreg.HKEY_LOCAL_MACHINE,
                r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers",
                "HwSchMode",
                2 if enable else 1,
            )
            return {"ok": ok, "message": "HAGS (GPU Scheduling) atualizado (reinicie para efeito)." if ok else msg, "error": None if ok else msg}

        if tweak_id == "telemetry_off":
            ok, msg = _write_reg_dword(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Policies\Microsoft\Windows\DataCollection",
                "AllowTelemetry",
                0 if enable else 1,
            )
            return {"ok": ok, "message": "Telemetria do Windows atualizada." if ok else msg, "error": None if ok else msg}

        if tweak_id == "ads_off":
            ok, msg = _write_reg_dword(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo",
                "Enabled",
                0 if enable else 1,
            )
            return {"ok": ok, "message": "ID de Publicidade atualizado." if ok else msg, "error": None if ok else msg}

        if tweak_id == "bing_off":
            ok, msg = _write_reg_dword(
                winreg.HKEY_CURRENT_USER,
                r"Software\Policies\Microsoft\Windows\Explorer",
                "DisableSearchBoxSuggestions",
                1 if enable else 0,
            )
            return {"ok": ok, "message": "Sugestões Bing no Menu Iniciar atualizadas." if ok else msg, "error": None if ok else msg}

        if tweak_id == "net_throttling_off":
            ok, msg = _write_reg_dword(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile",
                "NetworkThrottlingIndex",
                0xFFFFFFFF if enable else 10,
            )
            return {"ok": ok, "message": "Network Throttling atualizado." if ok else msg, "error": None if ok else msg}

        if tweak_id == "sys_resp_0":
            ok, msg = _write_reg_dword(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile",
                "SystemResponsiveness",
                0 if enable else 20,
            )
            return {"ok": ok, "message": "Prioridade de resposta multimídia atualizada." if ok else msg, "error": None if ok else msg}

        if tweak_id == "menu_delay_fast":
            try:
                with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop", 0, winreg.KEY_SET_VALUE) as key:
                    winreg.SetValueEx(key, "MenuShowDelay", 0, winreg.REG_SZ, "0" if enable else "400")
                return {"ok": True, "message": "Velocidade de menus atualizada."}
            except OSError as exc:
                return {"ok": False, "error": str(exc)}

        return {"ok": False, "error": f"Tweak desconhecido: {tweak_id}"}

    def get_startup_items(self) -> list[dict[str, str]]:
        """List Windows startup registry entries (read-only)."""
        items: list[dict[str, str]] = []
        locations = [
            (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", "Usuário (HKCU)"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Run", "Sistema (HKLM)"),
        ]
        for root, path, scope in locations:
            try:
                with winreg.OpenKey(root, path, 0, winreg.KEY_READ) as key:
                    i = 0
                    while True:
                        try:
                            name, val, _ = winreg.EnumValue(key, i)
                            items.append({"name": name, "command": str(val), "scope": scope})
                            i += 1
                        except OSError:
                            break
            except OSError:
                continue
        return items

    def create_restore_point(self) -> dict[str, Any]:
        """Create a Windows System Restore Point (requires Admin)."""
        if not is_admin():
            return {"ok": False, "error": "Execute como Administrador para criar um Ponto de Restauração."}
        rc, _, err = _run_ps(
            'Checkpoint-Computer -Description "AZOTIMIZER Backup" -RestorePointType "MODIFY_SETTINGS"',
            timeout=60,
        )
        if rc != 0:
            return {"ok": False, "error": err or "Não foi possível criar o ponto de restauração."}
        return {"ok": True, "message": "Ponto de Restauração 'AZOTIMIZER Backup' criado com sucesso!"}
