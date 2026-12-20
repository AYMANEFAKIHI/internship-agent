from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    dry_run: bool = True  # safe by default: nothing is ever sent
    approval_level: int = 1  # 1=approve every application, 2=approve borderline, 3=auto (disabled in MVP)
    max_scored_per_run: int = 30
    min_score: int = 60
    max_applications_per_day: int = 10
    # Auto-send is OFF unless auto_send_min_score > 0. It only approves offers that have a contact email,
    # at most auto_send_max_per_day per day, and only after auto_send_after_manual human-handled applications.
    auto_send_min_score: int = 0
    auto_send_max_per_day: int = 3
    auto_send_after_manual: int = 20
    dashboard_url: str = "https://internship-agent-dashboard.vercel.app"
    cv_fr_path: str = "data/cv/cv_fr.pdf"
    cv_en_path: str = "data/cv/cv_en.pdf"
    llm_provider: str = "mock"
    gemini_api_key: str = ""
    groq_api_key: str = ""
    tavily_api_key: str = ""
    exa_api_key: str = ""
    database_url: str = ""
    gmail_address: str = ""
    gmail_app_password: str = ""
    report_recipient: str = ""   # env REPORT_RECIPIENT; empty = the configured Gmail account. Must equal it (own mailbox only).


def get_settings() -> Settings:
    return Settings()
