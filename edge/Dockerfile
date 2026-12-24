FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir opencv-python-headless==4.12.0.88
RUN addgroup --system edgegroup && adduser --system --ingroup edgegroup edgeuser
COPY edge_agent.py /app/edge_agent.py
RUN mkdir -p /var/lib/edge && chown -R edgeuser:edgegroup /app /var/lib/edge
USER edgeuser
CMD ["python", "/app/edge_agent.py", "--stream"]
