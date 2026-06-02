FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server.py .
COPY team_sheet_generator.html .
COPY entrypoint.sh .
RUN chmod +x entrypoint.sh

EXPOSE 5555

ENTRYPOINT ["./entrypoint.sh"]
