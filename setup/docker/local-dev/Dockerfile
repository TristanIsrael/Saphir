FROM alpine:3.24

ENV TERM=xterm-256color

RUN apk update && \
    apk add --no-cache \
        bash \
        abuild \
        build-base \
        git \
        curl \
        wget \
        ca-certificates \
        openssh-client \
        python3 \
        py3-pip \
        cmake \
        ninja \
        pkgconf \
        coreutils \
        util-linux \
        sudo \
        shadow \
        lxc \
        dnsmasq \
        iptables \
        iproute2 \
        squashfs-tools \
        binutils

# The LXC packages above are needed to build saphir-container-eset in this
# image: the APKBUILD boots a real LXC container (lxc-start/lxc-attach +
# dhclient + apt) and squashes its rootfs (mksquashfs), while setup-
# lxc-network.sh (same directory) provides the in-container network setup
# (bridge/dnsmasq/NAT). Note: `lxc` is very likely also pulled in by
# safecor-container-debian (a makedepends of the APKBUILD) via abuild's
# dependency resolution, but it is listed here explicitly so the dev image
# stays self-contained. See docs/development/building.md.

# Get the official key for Safecor repository
RUN curl -L -o /etc/apk/keys/safecor.rsa.pub https://alefbet.net/github/safecor/safecor.rsa.pub
RUN curl -L -o /etc/apk/keys/saphir.rsa.pub https://alefbet.net/github/saphir/saphir.rsa.pub
RUN chmod 644 /etc/apk/keys/saphir.rsa.pub

# Update repositories list
RUN echo "https://alefbet.net/github/safecor" >> /etc/apk/repositories
RUN echo "https://alefbet.net/github/saphir" >> /etc/apk/repositories
RUN apk update 

# Create a build user
RUN useradd -G wheel,abuild -m -s /bin/bash builder

# Add user to sudoers
RUN echo "%wheel ALL=(ALL:ALL) NOPASSWD: ALL" > /etc/sudoers.d/wheel 
RUN chmod 0440 /etc/sudoers.d/wheel 
RUN chown root:root /etc/sudoers.d/wheel 

# Add the abuild public key
RUN mkdir -p /home/builder/.abuild
RUN chown builder:builder /home/builder/.abuild
RUN chmod 700 /home/builder/.abuild
COPY saphir.rsa.pub /home/builder/.abuild
RUN echo "PACKAGER_PRIVKEY=\"/home/builder/.abuild/saphir.rsa\"" > /home/builder/.abuild/abuild.conf
RUN chown builder:builder /home/builder/.abuild/*
RUN chmod 700 /home/builder/.abuild/*

# Set a login message for the private key
RUN echo "DON'T FORGET TO PUT THE PRIVATE KEY IN THE CONTAINER BEFORE USING ABUILD" > /etc/motd

USER builder 
WORKDIR /home/builder 

CMD ["/bin/bash"]