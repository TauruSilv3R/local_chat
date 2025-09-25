import argparse, os, uuid
from core.config import Settings
from chat.memory import ChatMemory
from models.backends.llama_cpp_backend import LlamaCppBackend
from chat.pipeline import ChatPipeline

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", default=str(uuid.uuid4())[:8])
    ap.add_argument("--model-path", default=None)
    args = ap.parse_args()

    st = Settings()
    if args.model_path: st.model_path = args.model_path
    sess_path = f"{st.session_dir}/{args.session}.json"
    memory = ChatMemory(sess_path)

    backend = LlamaCppBackend(st)
    pipe = ChatPipeline(backend, st, memory)

    print(f"session={args.session} model={os.path.basename(st.model_path)} ready.\n")
    while True:
        try:
            user_text = input("you › ").strip()
            if not user_text: continue
            if user_text.startswith("/reset"):
                memory.messages.clear(); memory.save(); print("history cleared."); continue
            if user_text.startswith("/exit"): break

            print("assistant › ", end="", flush=True)
            for tok in pipe.stream_reply(user_text):
                print(tok, end="", flush=True)
            print()
        except (KeyboardInterrupt, EOFError):
            print("\nbye."); break

if __name__ == "__main__":
    main()
