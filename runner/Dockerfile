FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 MPLBACKEND=Agg MPLCONFIGDIR=/tmp/mpl
RUN pip install --no-cache-dir numpy pandas scipy matplotlib openpyxl xlsxwriter python-docx \
 && useradd -u 10003 -M -s /usr/sbin/nologin sandbox
COPY runner.py /runner.py
CMD ["python", "/runner.py"]
