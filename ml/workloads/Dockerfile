# Everything the recording lab runs, in one image. The miners are compiled here from pinned commits,
# so no miner program is ever stored in a Windows folder. They can only reach the fake pool.
FROM debian:trixie-slim AS miners
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates build-essential cmake automake \
    autoconf pkg-config libtool libuv1-dev libssl-dev libhwloc-dev libcurl4-openssl-dev libgmp-dev zlib1g-dev
WORKDIR /xmrig
RUN git init -q && git fetch -q --depth 1 https://github.com/xmrig/xmrig.git be97bc8f864fdd94b1c336c8ee62136578f0b080 \
 && git checkout -q FETCH_HEAD && mkdir build && cd build \
 && cmake .. -DWITH_OPENCL=OFF -DWITH_CUDA=OFF >/dev/null && make -j4 >/dev/null
WORKDIR /cpuminer
RUN git init -q && git fetch -q --depth 1 https://github.com/JayDDee/cpuminer-opt.git 2b1037a7c76cda00d30bce1c6c6a0b71a953b888 \
 && git checkout -q FETCH_HEAD && ./autogen.sh >/dev/null 2>&1 \
 && CFLAGS="-O3 -march=haswell -maes" ./configure --with-curl >/dev/null && (make -j4 >/tmp/make.log 2>&1 || { grep -m5 -A3 "rror" /tmp/make.log; exit 1; })

FROM python:3.13-slim-trixie
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg zstd xz-utils gcc libc6-dev cpulimit procps \
    libuv1t64 libhwloc15 libcurl4t64 libgmp10 nodejs && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir numpy==2.3.5 scikit-learn==1.7.2
COPY --from=miners /xmrig/build/xmrig /cpuminer/cpuminer /usr/local/bin/
# the disguise: another name, baked into the image, so that nothing is dropped or renamed at run time
RUN cp /usr/local/bin/xmrig /usr/local/bin/report-sync
WORKDIR /work
COPY run.py fake_pool.py server.js ./
ENTRYPOINT ["python", "-u", "run.py"]
