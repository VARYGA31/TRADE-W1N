FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY panel.py test_panel.py astra.py pulse.py paper.py charts.py gpt_review.py history.py test_pulse.py test_paper.py test_review.py test_gpt.py test_history.py test_startup.py ./
RUN python -m unittest
WORKDIR /data
CMD ["python", "-u", "/app/pulse.py"]
