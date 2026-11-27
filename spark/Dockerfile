# FROM apache/spark:3.5.1-python3

# USER root
# RUN pip install --no-cache-dir pymongo \
#  && mkdir -p /checkpoints /tmp/ivy \
#  && chown -R spark:spark /checkpoints /tmp/ivy
# USER spark


FROM apache/spark:3.5.1-python3

USER root

RUN pip install --no-cache-dir pymongo==4.10.1 \
    && mkdir -p /checkpoints /tmp/ivy \
    && chown -R spark:spark /checkpoints /tmp/ivy

USER spark
