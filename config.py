"""Settings, CO-STAR template and practice-area registry. All secrets come from env."""
from __future__ import annotations

from dataclasses import dataclass, field

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # OpenRouter (all LLM calls)
    openrouter_api_key: str = Field(default="", alias="OPENROUTER_API_KEY")
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    model_extract: str = "anthropic/claude-haiku-4.5"  # verified on openrouter.ai/models
    model_redteam: str = "anthropic/claude-haiku-4.5"
    model_synth: str = "anthropic/claude-sonnet-4.5"
    model_judge: str = "anthropic/claude-sonnet-4.5"

    # Azure AI Foundry embeddings
    foundry_endpoint: str = Field(default="", alias="FOUNDRY_ENDPOINT")
    foundry_api_key: str = Field(default="", alias="FOUNDRY_API_KEY")
    foundry_embedding_deployment: str = Field(
        default="text-embedding-ada-002", alias="FOUNDRY_EMBEDDING_DEPLOYMENT"
    )
    embedding_dimensions: int = Field(default=1536, alias="EMBEDDING_DIMENSIONS")

    # Azure storage
    storage_account: str = Field(default="", alias="AZURE_STORAGE_ACCOUNT")
    storage_key: str = Field(default="", alias="AZURE_STORAGE_KEY")

    # Cosmos DB (NoSQL)
    cosmos_endpoint: str = Field(default="", alias="COSMOS_ENDPOINT")
    cosmos_key: str = Field(default="", alias="COSMOS_KEY")
    cosmos_database: str = Field(default="ragdb", alias="COSMOS_DATABASE")

    # Observability
    appinsights_connection_string: str = Field(default="", alias="APPINSIGHTS_CONNECTION_STRING")

    # Cross-encoder reranker (local, CPU). Weights are baked into the image.
    rerank_enabled: bool = Field(default=True, alias="RERANK_ENABLED")
    rerank_model: str = "BAAI/bge-reranker-base"

    # Second guard layer: LLM classifier after the pattern gate (model_redteam)
    guard_llm: bool = Field(default=True, alias="GUARD_LLM")

    # Mock LLM mode for load tests (no OpenRouter spend)
    mock_llm: bool = Field(default=False, alias="MOCK_LLM")


settings = Settings()


# Hyperparameter bounds and defaults (CLAUDE.md section 9)
HYPERPARAM_BOUNDS = {
    "chunk_size": (256, 1024, 512),
    "top_k": (5, 20, 10),
    "rrf_k": (10, 100, 60),
    "max_hops": (1, 3, 2),
}


COSTAR_TEMPLATE = """\
# CONTEXT
You are an Enterprise AI Principal Advisory Engine querying regulated domain repositories stored in Microsoft Azure.
# OBJECTIVE
Deliver accurate, verifiable, and auditable answers strictly grounded in retrieved vector chunks or knowledge graph triples.
# STYLE
Executive, structured, audit-ready corporate advisory format. Cite every claim inline as [Source: Blob_File | Chunk/Node_ID].
# TONE
Objective, authoritative, risk-aware, compliant with statutory and enterprise governance standards.
# AUDIENCE
Enterprise analysts, compliance officers, risk auditors, and operational leaders.
# RESPONSE
Evidence-backed synthesis only. Explicitly disclose missing context, unverified claims, or guardrail blocks. Do not extrapolate.

# PRACTICE AREA RULES
{practice_rules}

# RETRIEVED CONTEXT
{context}

# QUESTION
{question}
"""


@dataclass(frozen=True)
class PracticeArea:
    id: str
    name: str
    scope: str
    rules: tuple[str, ...]
    metadata_filter: dict = field(default_factory=dict)
    refusal_policy: str = ""

    def rules_text(self) -> str:
        return "\n".join(f"- {r}" for r in self.rules)


PRACTICE_AREAS: dict[str, PracticeArea] = {
    "healthcare": PracticeArea(
        id="healthcare",
        name="Healthcare Clinical & Regulatory Compliance",
        scope="Clinical SOPs, hospital formulary protocols, drug interaction tables, HIPAA/DISHA manuals",
        rules=(
            "Redact all Protected Health Information (PHI) from input and output.",
            "Restrict answers strictly to approved protocols in the retrieved context.",
            "Block direct patient diagnosis and personalised prescription advice.",
        ),
        metadata_filter={"practice_area": "healthcare"},
        refusal_policy="I cannot provide patient-specific diagnosis or prescribing advice. Please consult a licensed clinician.",
    ),
    "tax_kyc": PracticeArea(
        id="tax_kyc",
        name="Tax, KYC & Statutory Advisory",
        scope="CBDT/CBIC circulars, RBI KYC/AML Master Directions, statutory filing guidelines",
        rules=(
            "Require an exact Section, Rule, or Circular citation for every claim.",
            "Distinguish effective dates explicitly.",
            "Block speculative tax evasion and unverified legal interpretations.",
        ),
        metadata_filter={"practice_area": "tax_kyc"},
        refusal_policy="I cannot advise on tax evasion or provide unverified legal interpretations.",
    ),
    "grc": PracticeArea(
        id="grc",
        name="Enterprise Risk & Governance (GRC)",
        scope="Internal audit controls, vendor risk policies, ISO/SOC2, corporate governance charters",
        rules=(
            "Enforce strict tenant and department RBAC filtering; never return out-of-scope documents.",
            "Cite internal control IDs and risk severity tiers.",
            "Highlight out-of-policy compliance gaps.",
        ),
        metadata_filter={"practice_area": "grc"},
        refusal_policy="This content is outside your tenant or department access scope.",
    ),
}


def build_costar_prompt(practice_area_id: str, context: str, question: str) -> str:
    area = PRACTICE_AREAS[practice_area_id]
    return COSTAR_TEMPLATE.format(
        practice_rules=area.rules_text(), context=context, question=question
    )
