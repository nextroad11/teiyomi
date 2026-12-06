import json,base64,re,sys
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
L=open('log.txt',encoding='utf-8').read().splitlines()
M=sys.argv[2] if len(sys.argv)>2 else 'SEALED'
b=[n for n,l in enumerate(L) if l.endswith(M+'_BEGIN')][-1];e=[n for n,l in enumerate(L) if l.endswith(M+'_END')][-1]
box=json.loads(base64.b64decode(''.join(re.sub(r'^.*?Z ','',l,count=1).strip() for l in L[b+1:e])))
priv=X25519PrivateKey.from_private_bytes(bytes.fromhex(open('study_priv.hex').read()))
k=HKDF(algorithm=hashes.SHA256(),length=32,salt=None,info=b"teiyomi-seal").derive(priv.exchange(X25519PublicKey.from_public_bytes(bytes.fromhex(box['epk']))))
ub=lambda s:base64.b64decode(s+'='*(-len(s)%4))
open(sys.argv[1],'wb').write(AESGCM(k).decrypt(ub(box['iv']),ub(box['ct']),None))
