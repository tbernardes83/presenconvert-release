from security_limits import bounded_zlib, MAX_SWF_BYTES, MAX_SWF_TAGS
import glob,struct,zlib,collections
class B:
 def __init__(s,d):s.d=d;s.p=0
 def u(s,n):
  if not n:return 0
  if s.p+n>len(s.d)*8:raise ValueError("SWF truncado")
  v=int.from_bytes(s.d[s.p//8:(s.p+n+7)//8],'big');v=(v>>((-s.p-n)%8))&((1<<n)-1);s.p+=n;return v
 def i(s,n):
  v=s.u(n);return v-(1<<n) if n and v>>(n-1) else v
 def align(s):s.p=(s.p+7)//8*8
 def rect(s):n=s.u(5);r=[s.i(n) for _ in range(4)];s.align();return r
 def take(s,n):
  s.align();p=s.p//8;s.p+=n*8;
  if s.p>len(s.d)*8:raise ValueError("SWF truncado")
  return s.d[p:p+n]
 def le(s,n=2):return int.from_bytes(s.take(n),'little')
def parse(p):
 with open(p,'rb') as f:
  header=f.read(8)
  if len(header)!=8 or header[:3] not in (b'FWS',b'CWS'):raise ValueError('Formato SWF não suportado')
  expected=int.from_bytes(header[4:8],'little')-8
  if not 0<expected<=MAX_SWF_BYTES:raise ValueError('SWF inválido ou grande demais')
  body=f.read(MAX_SWF_BYTES+1)
  if len(body)>MAX_SWF_BYTES:raise ValueError('SWF grande demais')
 if header[:3]==b'CWS':d=bounded_zlib(body,expected)
 else:
  if len(body)!=expected:raise ValueError('SWF com tamanho incompatível')
  d=body
 b=B(d);r=b.rect();fps=b.le();frames=b.le();tags=[]
 while b.p<len(d)*8:
  if len(tags)>=MAX_SWF_TAGS:raise ValueError('Limite de tags SWF excedido')
  t=b.le();n=t&63;t>>=6
  if n==63:n=b.le(4)
  tags.append((t,b.take(n)))
  if t==0:break
 return r,tags
