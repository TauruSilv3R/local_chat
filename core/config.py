from pydantic_settings import BaseSettings
from pydantic import Field
from typing import List

class Settings(BaseSettings):
    model_path: str = Field(..., alias="MODEL_PATH")
    n_ctx: int = Field(8192, alias="N_CTX")
    n_threads: int = Field(8, alias="N_THREADS")
    n_gpu_layers: int = Field(0, alias="N_GPU_LAYERS")
    gpu: str = Field("auto", alias="GPU")
    template: str = Field("llama3", alias="TEMPLATE")

    temperature: float = Field(0.7, alias="TEMPERATURE")
    top_p: float = Field(0.95, alias="TOP_P")
    max_tokens: int = Field(512, alias="MAX_TOKENS")
    repeat_penalty: float = Field(1.1, alias="REPEAT_PENALTY")
    stop: List[str] = Field(default_factory=lambda: ["</s>", "<|end|>"], alias="STOP")

    session_dir: str = Field("sessions", alias="SESSION_DIR")
    log_level: str = Field("INFO", alias="LOG_LEVEL")

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        populate_by_name = True
