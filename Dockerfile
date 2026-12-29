FROM python:3.12-slim
WORKDIR /app
COPY astra.py pulse.py paper.py test_pulse.py test_paper.py ./
RUN python -m unittest
WORKDIR /data
CMD ["python", "-u", "/app/pulse.py"]
