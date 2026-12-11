"""Original native GGUF chat-template renderer from the local role benchmark."""
from jinja2.sandbox import ImmutableSandboxedEnvironment
from gguf_metadata import inspect

def template(path,prompt,style):
    if style=="manual":
        return ("<|startoftext|>" if path.name.startswith("LFM") else "")+"<|im_start|>system\nReturn JSON only.<|im_end|>\n<|im_start|>user\n"+prompt+"<|im_end|>\n<|im_start|>assistant\n"
    data=inspect(path,include_template=True)
    env=ImmutableSandboxedEnvironment(trim_blocks=True,lstrip_blocks=True)
    return env.from_string(data["tokenizer.chat_template"]).render(
        messages=[{"role":"system","content":"Return JSON only."},{"role":"user","content":prompt}],
        add_generation_prompt=True,enable_thinking=False,
        tools=None,bos_token="<|startoftext|>" if path.name.startswith("LFM") else "",eos_token="<|im_end|>",
        add_vision_id=False)
