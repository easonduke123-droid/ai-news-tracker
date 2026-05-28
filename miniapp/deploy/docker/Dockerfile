FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY . /app

ENV MINIAPP_HOST=0.0.0.0
ENV MINIAPP_PORT=7070

EXPOSE 7070

CMD ["python", "miniapp/backend/server.py"]
