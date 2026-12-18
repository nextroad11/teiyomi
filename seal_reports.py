"""reports/*.md を、アプリの合言葉の公開鍵で封をして reports_enc/*.json に置く（2026/12/18 殿の指示で暗号化）。

使い方: python3 seal_reports.py          # reports/*.md をすべて封をする（平文は .gitignore で commit されない）
封の形は main ブランチの scraper/crypt.py の seal と同じ。開けるのは合言葉（APP_PASS）を持つ側だけで、ここでは開けられない。
"""
import base64, glob, json, os, secrets
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
HERE = os.path.dirname(os.path.abspath(__file__))
PUB = open(os.path.join(HERE, 'pub.txt')).read().strip()  # data ブランチの enc/pub.txt と同じもの

def seal(pub_hex, plain):
    eph = X25519PrivateKey.generate()
    shared = eph.exchange(X25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex)))
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b'teiyomi-seal').derive(shared)
    iv = secrets.token_bytes(12); b64 = lambda b: base64.b64encode(b).decode()
    epk = eph.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return {'epk': epk.hex(), 'v': 1, 'iv': b64(iv), 'ct': b64(AESGCM(key).encrypt(iv, plain, None))}

if __name__ == '__main__':
    os.makedirs(os.path.join(HERE, 'reports_enc'), exist_ok=True)
    n = 0
    for f in sorted(glob.glob(os.path.join(HERE, 'reports', '2*.md'))):
        box = seal(PUB, open(f, 'rb').read())
        json.dump(box, open(os.path.join(HERE, 'reports_enc', os.path.basename(f)[:-3] + '.json'), 'w')); n += 1
    print(f'{n}件に封をしました')
