#!/usr/bin/env python3
"""Extract an APK's v2/v3 signing-certificate SHA-1 (the FCM `cert` field).

Usage: python tools/apk_cert_sha1.py base.apk
Only needed if a future Blink app version rotates its signing certificate;
put the printed SHA-1 into blinkpush/constants.py:APP_SIGNING_CERT_SHA1.
"""
import struct, hashlib, sys
apk=sys.argv[1]
data=open(apk,"rb").read()
# find End of Central Directory to locate Central Directory offset
# simpler: find APK Sig Block magic
magic=b"APK Sig Block 42"
i=data.rfind(magic)
if i<0: print("no v2/v3 signing block"); sys.exit(1)
# the 8 bytes before magic = size of block (repeated). Block start:
blk_size_after=struct.unpack("<Q", data[i-8:i])[0]
# block starts at: (i+16) is end; block = data[start:i+16]; start = (i+16) - (blk_size_after+8)
end=i+16
start=end-(blk_size_after+8)
# first 8 bytes at start = size (same). iterate id-value pairs between start+8 and i-8
p=start+8
limit=i-8
certs=[]
while p < limit:
    pair_len=struct.unpack("<Q", data[p:p+8])[0]
    pid=struct.unpack("<I", data[p+8:p+12])[0]
    val=data[p+12:p+8+pair_len]
    if pid in (0x7109871a,0xf05368c0):
        # signed data block: parse sequence of length-prefixed signers
        def seq(b):
            out=[];o=0
            while o+4<=len(b):
                l=struct.unpack("<I",b[o:o+4])[0];o+=4
                out.append(b[o:o+l]);o+=l
            return out
        signers=seq(val[4:]) if len(val)>=4 else []
        for s in signers:
            # signer: signed_data(len-prefixed) + ...
            o=0
            sd_len=struct.unpack("<I",s[o:o+4])[0];o+=4
            sd=s[o:o+sd_len]
            # signed_data: digests(seq) + certificates(seq) + ...
            o2=0
            dlen=struct.unpack("<I",sd[o2:o2+4])[0];o2+=4+dlen  # skip digests
            clen=struct.unpack("<I",sd[o2:o2+4])[0];o2+=4
            cblock=sd[o2:o2+clen]
            for c in seq(cblock):
                certs.append((pid,c))
    p+=8+pair_len
seen=set()
for pid,der in certs:
    h1=hashlib.sha1(der).hexdigest()
    if h1 in seen: continue
    seen.add(h1)
    scheme={0x7109871a:"v2",0xf05368c0:"v3"}.get(pid,hex(pid))
    print(f"[{scheme}] SHA1={h1}")
    print(f"       SHA256={hashlib.sha256(der).hexdigest()}")
    print(f"       der_len={len(der)}")
