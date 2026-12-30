import os

# These servers use a new thread per request. Kept connections would pile up.
os.environ.setdefault("DB_CONN_MAX_AGE", "0")
# Two extra brands exist only here, to prove that brands stay separate.
os.environ["BRANDS"] = "gogully,second,third"
os.environ["REDIS_URL"] = ""
for _name in ("KEY_ID", "KEY_SECRET", "WEBHOOK_SECRET"):
    os.environ[f"RAZORPAY_{_name}"] = ""  # Tests never call Razorpay.
for _name in ("API_KEY", "API_SECRET", "WAREHOUSE", "LIVE"):
    os.environ[f"NIMBUS_{_name}"] = ""  # Tests never call NimbusPost.
os.environ["S3_BUCKET"] = ""
os.environ["OMS_CHANNEL_KEY"] = "g" * 40
os.environ["OMS_SECOND_CHANNEL_KEY"] = "f" * 40
os.environ["OMS_THIRD_CHANNEL_KEY"] = ""
os.environ["CRON_SECRET"] = "c" * 40

from .development import *

DEBUG = False
ALLOWED_HOSTS = ["testserver", "localhost", "127.0.0.1"]
CELERY_TASK_ALWAYS_EAGER = True
