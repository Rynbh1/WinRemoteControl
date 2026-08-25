"""Accès au serveur : nom mDNS, certificat HTTPS, QR code de couplage.

Trois petites choses qui règlent le même agacement : retrouver et rejoindre le PC
depuis le téléphone sans retaper une adresse IP qui change de réseau en réseau.

Le HTTPS mérite une explication
-------------------------------
Il n'est **pas** activé par défaut, et c'est délibéré : un certificat auto-signé
fait afficher un avertissement à Safari tant qu'on ne l'a pas approuvé dans les
réglages d'iOS, et basculer le serveur en HTTPS casserait le signet existant.

Il sert à débloquer deux choses qu'iOS réserve aux contextes sécurisés : la
lecture du presse-papiers du téléphone, et les service workers (mise en cache hors
ligne). Quand tu en auras besoin, le certificat est là et l'écoute chiffrée démarre
en parallèle du HTTP, sur un autre port — l'ancienne adresse continue de marcher.
"""

import datetime
import io
import os
import socket

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CERT_PATH = os.path.join(BASE_DIR, "winremote-cert.pem")
KEY_PATH = os.path.join(BASE_DIR, "winremote-key.pem")

MDNS_NAME = "winremote"


def local_ip():
    """Adresse de la machine sur le réseau local."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # Aucune donnée n'est envoyée : on demande juste au système quelle
        # interface il utiliserait pour sortir, ce qui donne la bonne adresse
        # quand plusieurs cartes réseau coexistent.
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


# ==========================================================================
# NOM mDNS
# ==========================================================================

_zeroconf = None
_service = None


def start_mdns(port):
    """Publie « winremote.local » sur le réseau local.

    iOS résout les noms en .local par Bonjour, sans configuration : l'adresse
    devient stable même quand le routeur change l'IP de la machine.
    """
    global _zeroconf, _service
    if _zeroconf is not None:
        return True
    try:
        from zeroconf import Zeroconf, ServiceInfo

        ip = local_ip()
        _service = ServiceInfo(
            "_http._tcp.local.",
            f"{MDNS_NAME}._http._tcp.local.",
            addresses=[socket.inet_aton(ip)],
            port=port,
            properties={"path": "/"},
            # server= publie l'enregistrement A : c'est lui qui rend le nom
            # tapable directement dans la barre d'adresse.
            server=f"{MDNS_NAME}.local.",
        )
        _zeroconf = Zeroconf()
        _zeroconf.register_service(_service)
        return True
    except Exception:
        _zeroconf = None
        return False


def stop_mdns():
    global _zeroconf, _service
    if _zeroconf is None:
        return
    try:
        if _service is not None:
            _zeroconf.unregister_service(_service)
        _zeroconf.close()
    except Exception:
        pass
    _zeroconf = None
    _service = None


def mdns_active():
    return _zeroconf is not None


# ==========================================================================
# CERTIFICAT
# ==========================================================================

def ensure_certificate(days=3650):
    """Crée le certificat auto-signé s'il n'existe pas déjà.

    Il couvre le nom mDNS, l'adresse locale du moment et 127.0.0.1 : sans ces
    noms alternatifs, Safari refuse la connexion même après approbation.
    """
    if os.path.isfile(CERT_PATH) and os.path.isfile(KEY_PATH):
        return CERT_PATH, KEY_PATH

    from cryptography import x509
    from cryptography.x509.oid import NameOID
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    import ipaddress

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, f"{MDNS_NAME}.local"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "WinRemote"),
    ])

    alt_names = [
        x509.DNSName(f"{MDNS_NAME}.local"),
        x509.DNSName("localhost"),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
    ]
    try:
        alt_names.append(x509.IPAddress(ipaddress.ip_address(local_ip())))
    except Exception:
        pass

    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=days))
        .add_extension(x509.SubjectAlternativeName(alt_names), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )

    with open(KEY_PATH, "wb") as f:
        f.write(key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        ))
    with open(CERT_PATH, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))

    return CERT_PATH, KEY_PATH


def certificate_exists():
    return os.path.isfile(CERT_PATH) and os.path.isfile(KEY_PATH)


# ==========================================================================
# QR CODE
# ==========================================================================

def qr_png(text, box_size=8):
    """QR code d'une adresse, en PNG.

    Évite de dicter « 10.192.17.113 » à quelqu'un ou de le retaper à chaque
    changement de réseau.
    """
    import qrcode

    qr = qrcode.QRCode(box_size=box_size, border=2)
    qr.add_data(text)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0b0e14", back_color="white").convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
