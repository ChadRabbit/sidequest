"""Ask a Gemini model (via agy, no tools) to critique or rebut. Usage: debate.py <model> <prompt_file> <out_file>"""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "v1/backend/src"))
from sidequest import config  # noqa: E402
from sidequest.llm import LLM  # noqa: E402

model, prompt_file, out_file = sys.argv[1:4]
llm = LLM("agy", model, config.load())
text = llm.chat(
    "You are a principal engineer and product designer reviewing an architecture for an open-source career "
    "upskilling tool that strangers will install from a LinkedIn post. Be blunt, specific and constructive. "
    "No praise padding. Number every point.",
    [{"role": "user", "content": Path(prompt_file).read_text()}],
    effort="high",
)
Path(out_file).write_text(text)
print(f"{model}: {len(text)} chars -> {out_file}")
