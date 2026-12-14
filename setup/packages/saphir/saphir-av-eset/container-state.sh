#!/bin/sh

lxc-info -n saphir-container-eset | grep '^State' | awk '{print $2}'
