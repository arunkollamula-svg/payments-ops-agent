import os
from dotenv import load_dotenv

load_dotenv()
DB = os.getenv("DATABASE_URL", "postgresql://postgres:dev@localhost:5432/postgres")