import os

class Config:
    SECRET_KEY = 'supersecretkey'
    SQLALCHEMY_DATABASE_URI = 'postgresql+psycopg2://postgres:Vani%401405@localhost/nexusboard'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "sk-your-api-key-here")  # <-- add your key here
    WTF_CSRF_ENABLED = False # Disable CSRF for Postman testing
