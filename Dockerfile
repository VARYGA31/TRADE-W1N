FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY astra.py pulse.py paper.py charts.py gpt_review.py history.py test_pulse.py test_paper.py test_review.py test_gpt.py test_history.py test_startup.py ./
RUN python -m unittest
WORKDIR /data
CMD ["python", "-u", "/app/pulse.py"]
