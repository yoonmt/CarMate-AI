"""Read bounded GGUF metadata only. Tensor data stays on disk."""
import hashlib,struct

FORMATS={0:"B",1:"b",2:"H",3:"h",4:"I",5:"i",6:"f",7:"?",10:"Q",11:"q",12:"d"}
KEYS={"general.architecture","general.name","general.file_type","tokenizer.ggml.model","tokenizer.ggml.pre",
      "tokenizer.ggml.bos_token_id","tokenizer.ggml.eos_token_id","tokenizer.ggml.eot_token_id","tokenizer.chat_template"}

def inspect(path, *, include_template=False):
    size=path.stat().st_size
    with path.open("rb") as f:
        def read(n):
            if not 0<=n<=2**24 or f.tell()+n>size:raise ValueError("GGUF bound")
            b=f.read(n)
            if len(b)!=n:raise ValueError("short GGUF")
            return b
        def scalar(fmt):return struct.unpack("<"+fmt,read(struct.calcsize("<"+fmt)))[0]
        def skip(n):
            if n<0 or f.tell()+n>size:raise ValueError("GGUF skip")
            f.seek(n,1)
        def value(t, keep):
            if t in FORMATS:
                return scalar(FORMATS[t]) if keep else skip(struct.calcsize("<"+FORMATS[t]))
            if t==8:
                n=scalar("Q")
                return read(n).decode("utf8") if keep else skip(n)
            if t==9:
                item=scalar("I");count=scalar("Q")
                if count>10_000_000 or item==9:raise ValueError("invalid array")
                if item in FORMATS:
                    skip(count*struct.calcsize("<"+FORMATS[item]));return None
                for _ in range(count):value(item,False)
                return None
            raise ValueError(f"unexpected GGUF type {t}")
        assert read(4)==b"GGUF"
        version=scalar("I");tensors=scalar("Q");nkv=scalar("Q")
        if version not in {2,3} or nkv>500:raise ValueError("metadata version/count")
        out=dict(file=path.name,version=version,tensors=tensors,metadata_fields=nkv)
        for _ in range(nkv):
            k=value(8,True);t=scalar("I")
            keep=k in KEYS or k.endswith(".context_length")
            v=value(t,keep)
            if keep:
                out[k]=hashlib.sha256(v.encode()).hexdigest() if k=="tokenizer.chat_template" and isinstance(v,str) and not include_template else v
        return out
