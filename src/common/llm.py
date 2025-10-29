import os
from typing import Tuple, List, Dict
from tenacity import retry, stop_after_attempt, wait_exponential
from .logging import get_logger

TEMPERATURE = float(os.getenv("TEMPERATURE", "0.2"))

class SiliconFlowLLM():
    def __init__(self):
        from openai import OpenAI
        base_url = os.getenv("SILICONFLOW_BASE_URL")
        api_key = os.getenv("SILICONFLOW_API_KEY")
        if not base_url or not api_key:
            raise RuntimeError("Missing SILICONFLOW_BASE_URL or SILICONFLOW_API_KEY")
        self.client = OpenAI(base_url=base_url, api_key=api_key)
        self.model = os.getenv("LLM_MODEL") or ""
        self.log = get_logger("SiliconFlowLLM")

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=6), reraise=True)
    def summarize(self, question: str, evidence: str, max_tokens: int = 150) -> Tuple[str,int,int]:
        system = (
            "You are a factual news assistant. Use only the provided evidence."
            " Do not invent names/organizations/dates/numbers."
            " If information is missing, start with [MISSING:EVIDENCE]."
            " Output 1-2 concise sentences. No links in text."
        )
        user = f"Question: {question}\nEvidence(JSON or text):\n{evidence}"
        messages=[{"role":"system","content":system},{"role":"user","content":user}]
        try:
            # per-call timeout via with_options to avoid hangs
            client = self.client.with_options(timeout=30)
            resp = client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=TEMPERATURE,
                max_tokens=max_tokens,
            )
            msg = resp.choices[0].message.content.strip()
            usage = getattr(resp, "usage", None)
            tin = getattr(usage, "prompt_tokens", 0) if usage else 0
            tout = getattr(usage, "completion_tokens", 0) if usage else 0
            self.log.info("LLM ok | tokens_in=%s tokens_out=%s", tin, tout)
            return msg, tin, tout
        except Exception as e:
            preview = (evidence or "").strip().replace("\n"," ")[:200]
            self.log.error("LLM error: %s | preview=%s", str(e), preview)
            return (f"[MISSING:EVIDENCE] Temporary LLM error; based only on evidence preview: {preview}", 0, 0)

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=6), reraise=True)
    def write_article(self, bill_id: str, bill_title: str, answers: List[Dict], max_tokens: int = 600) -> Tuple[str,int,int]:
        system = (
            "You are a professional news writer. Write a concise, factual, markdown news brief "
            "based ONLY on the provided answers. Do not invent names/organizations/dates/numbers. "
            "No hyperlinks in the body. Keep ~10 short sentences, clear and readable."
        )
        user = (
            f"Bill: {bill_title or ''} ({bill_id})\n"
            f"Answers (JSON list with question_id and text):\n{answers}"
        )
        messages=[{"role":"system","content":system},{"role":"user","content":user}]
        try:
            client = self.client.with_options(timeout=30)
            resp = client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=TEMPERATURE,
                max_tokens=max_tokens,
            )
            msg = resp.choices[0].message.content.strip()
            usage = getattr(resp, "usage", None)
            tin = getattr(usage, "prompt_tokens", 0) if usage else 0
            tout = getattr(usage, "completion_tokens", 0) if usage else 0
            self.log.info("LLM article ok | tokens_in=%s tokens_out=%s", tin, tout)
            return msg, tin, tout
        except Exception as e:
            preview = (str(answers) or "").strip().replace("\n"," ")[:200]
            self.log.error("LLM article error: %s | preview=%s", str(e), preview)
            return (f"[MISSING:EVIDENCE] Unable to generate article from answers preview: {preview}", 0, 0)

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=6), reraise=True)
    def write_article_json(self, bill_id: str, bill_title: str, bill_url: str, bill_raw: Dict, committees_hint: List[str] = None, max_tokens: int = 1200, temperature: float = None) -> Tuple[str,int,int]:
        temp = temperature if temperature is not None else TEMPERATURE
        system = (
            "You output JSON ONLY. Generate one JSON object with exactly these fields: "
            "bill_id (string), bill_title (string), sponsor_bioguide_id (string or null), "
            "bill_committee_ids (array of strings), article_content (string). "
            "Use ONLY the provided bill JSON evidence from Congress.gov. Do not invent data. "
            "If a field is missing, use null (for sponsor_bioguide_id) or [] (for bill_committee_ids). "
            "The article_content must be Markdown with a top-level heading '## {bill_title} ({bill_id})', "
            "and must include working hyperlinks to relevant Congress.gov pages. Use only https://www.congress.gov links. "
            "When linking to members or committees, prefer the absolute URLs present inside bill_raw if any; otherwise omit. "
            "Include a [Full text] link using the provided bill_url. "
            "Write ~10-14 short sentences in a cohesive, single news article. "
            "Within the article body, you MUST explicitly answer the following seven questions using ONLY the provided evidence (bill_raw, committees_hint). "
            "If a point is unknown from the evidence, write '[MISSING:EVIDENCE]'. "
            "The seven questions are: "
            "1) What does the bill do (primary purpose/scope)? "
            "2) Who is the sponsor (use bioguide id if available)? "
            "3) Which committees are involved (use committees_hint as comma-separated codes if provided)? "
            "4) What is the current status and latest relevant date? "
            "5) What are key provisions or funding levels explicitly stated? "
            "6) What impacts or beneficiaries are mentioned in the evidence? "
            "7) What are the next steps in the legislative process per the evidence)? "
        )
        # Guidance for committee codes extraction
        system += (
            " For bill_committee_ids, collect the official committee codes (e.g., HSRU, HSGO). "
            "Read them from fields like committeeCode/systemCode/code in bill_raw committees. "
            "If no explicit code is present, derive it from the last path segment of the committee URL in bill_raw (e.g., /committee/.../hsgo00 -> HSGO). "
            "Return unique uppercase codes with FIRST 4 LETTERS ONLY (letters only)."
        )
        # If we have a committees_hint (from the official committees endpoint), prefer it
        system += (
            " If committees_hint is provided and non-empty, set bill_committee_ids EXACTLY to committees_hint."
        )
        user = (
            f"bill_id: {bill_id}\n"
            f"bill_title: {bill_title}\n"
            f"bill_url: {bill_url}\n"
            f"committees_hint: {committees_hint or []}\n"
            f"bill_raw JSON:\n{bill_raw}"
        )
        messages=[{"role":"system","content":system},{"role":"user","content":user}]
        try:
            client = self.client.with_options(timeout=40)
            resp = client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=temp,
                max_tokens=max_tokens,
                response_format={"type":"json_object"},
            )
            msg = resp.choices[0].message.content.strip()
            usage = getattr(resp, "usage", None)
            tin = getattr(usage, "prompt_tokens", 0) if usage else 0
            tout = getattr(usage, "completion_tokens", 0) if usage else 0
            self.log.info("LLM article-json ok | tokens_in=%s tokens_out=%s", tin, tout)
            return msg, tin, tout
        except Exception as e:
            preview = (str(bill_raw) or "").strip().replace("\n"," ")[:200]
            self.log.error("LLM article-json error: %s | preview=%s", str(e), preview)
            return ("{}", 0, 0)

def get_llm():
    return SiliconFlowLLM()
