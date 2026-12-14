# 3Rhythm Simulator (simulation only) - online version (Hugging Face Docker Space, or any Docker host).
# Built from the folder that sim_demo/deploy/make_space.py creates. Production firmware,
# echobin_host.py and the dashboard are not part of this image (only dashboard/echobin_db.py,
# which the simulation uses to write its demo database).
FROM python:3.12-slim

RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user PATH=/home/user/.local/bin:$PATH \
    TFHUB_CACHE_DIR=/home/user/app/.tfhub_cache PYTHONUNBUFFERED=1 TF_CPP_MIN_LOG_LEVEL=2
WORKDIR /home/user/app

COPY --chown=user requirements.txt .
RUN pip install --no-cache-dir --user -r requirements.txt

COPY --chown=user . .

# Downloads YAMNet into the image and checks every sample WAV goes to the right bin.
# If any sample is wrong, the build stops here and the old version stays online.
RUN python sim_demo/check_samples.py

ENV ECHOBIN_PUBLIC=1 PORT=7860
EXPOSE 7860
CMD ["python", "sim_demo/sim_server.py", "--public"]
