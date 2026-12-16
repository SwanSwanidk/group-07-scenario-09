FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY backend-api/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend-api/app ./app
COPY configurations ./configurations
COPY mqtt_connection.py ./
COPY database/registration.sql ./database/registration.sql
COPY database/personal_access.sql ./database/personal_access.sql
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
