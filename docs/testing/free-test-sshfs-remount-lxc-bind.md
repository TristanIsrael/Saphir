# Free test

## Capture of the `ps` before the OOM

```
cat /tmp/ps.out
PID   USER     TIME  COMMAND
    1 root      0:00 /sbin/init
    2 root      0:00 [kthreadd]
    3 root      0:00 [pool_workqueue_]
    4 root      0:00 [kworker/R-rcu_g]
    5 root      0:00 [kworker/R-sync_]
    6 root      0:00 [kworker/R-kvfre]
    7 root      0:00 [kworker/R-slub_]
    8 root      0:00 [kworker/R-netns]
    9 root      0:00 [kworker/0:0-eve]
   10 root      0:00 [kworker/0:0H-ev]
   11 root      0:00 [kworker/0:1-eve]
   12 root      0:00 [kworker/u32:0-e]
   13 root      0:00 [kworker/R-mm_pe]
   14 root      0:00 [kworker/u32:1-i]
   15 root      0:00 [ksoftirqd/0]
   16 root      0:00 [rcu_preempt]
   17 root      0:00 [rcu_exp_par_gp_]
   18 root      0:00 [rcu_exp_gp_kthr]
   19 root      0:00 [migration/0]
   20 root      0:00 [cpuhp/0]
   21 root      0:00 [cpuhp/1]
   22 root      0:00 [migration/1]
   23 root      0:00 [ksoftirqd/1]
   25 root      0:00 [kworker/1:0H-ev]
   26 root      0:00 [cpuhp/2]
   27 root      0:00 [migration/2]
   28 root      0:00 [ksoftirqd/2]
   29 root      0:00 [kworker/2:0-eve]
   30 root      0:00 [kworker/2:0H-ev]
   31 root      0:00 [cpuhp/3]
   32 root      0:00 [migration/3]
   33 root      0:00 [ksoftirqd/3]
   34 root      0:00 [kworker/3:0-cgr]
   35 root      0:00 [kworker/3:0H-ev]
   36 root      0:00 [cpuhp/4]
   37 root      0:00 [migration/4]
   38 root      0:00 [ksoftirqd/4]
   39 root      0:00 [kworker/4:0-eve]
   40 root      0:00 [kworker/4:0H-ev]
   41 root      0:00 [cpuhp/5]
   42 root      0:00 [migration/5]
   43 root      0:00 [ksoftirqd/5]
   44 root      0:00 [kworker/5:0-eve]
   45 root      0:00 [kworker/5:0H-kb]
   46 root      0:00 [cpuhp/6]
   47 root      0:00 [migration/6]
   48 root      0:00 [ksoftirqd/6]
   49 root      0:00 [kworker/6:0-eve]
   50 root      0:00 [kworker/6:0H-ev]
   51 root      0:00 [cpuhp/7]
   52 root      0:00 [migration/7]
   53 root      0:00 [ksoftirqd/7]
   54 root      0:00 [kworker/7:0-eve]
   55 root      0:00 [kworker/7:0H-ev]
   56 root      0:00 [kworker/u33:0-k]
   57 root      0:00 [kworker/u34:0-e]
   58 root      0:00 [kworker/u35:0-e]
   59 root      0:00 [kworker/u36:0-e]
   60 root      0:00 [kworker/u37:0-e]
   61 root      0:00 [kworker/u38:0-e]
   62 root      0:00 [kworker/u39:0-e]
   64 root      0:00 [kdevtmpfs]
   65 root      0:00 [kworker/R-inet_]
   66 root      0:00 [rcu_tasks_kthre]
   67 root      0:00 [rcu_tasks_trace]
   68 root      0:00 [kauditd]
   69 root      0:00 [oom_reaper]
   71 root      0:00 [kworker/R-write]
   72 root      0:00 [kcompactd0]
   73 root      0:00 [ksmd]
   74 root      0:00 [khugepaged]
   75 root      0:00 [kworker/R-kbloc]
   76 root      0:00 [kworker/R-blkcg]
   77 root      0:00 [kworker/R-kinte]
   78 root      0:00 [kworker/6:1-eve]
   79 root      0:00 [xen-balloon]
   80 root      0:00 [kworker/R-ata_s]
   81 root      0:00 [kworker/R-md_bi]
   82 root      0:00 [watchdogd]
   83 root      0:00 [kworker/R-quota]
   84 root      0:00 [kworker/u33:1-e]
   85 root      0:05 [kswapd0]
   86 root      0:00 [kworker/6:1H-kb]
   87 root      0:00 [kworker/u39:2-e]
  108 root      0:00 [kworker/u39:3-f]
  109 root      0:00 [kworker/R-kthro]
  110 root      0:00 [kworker/u36:1-e]
  112 root      0:00 [kworker/5:1-cgr]
  127 root      0:00 [kworker/u36:2-e]
  129 root      0:00 [kworker/u34:1-e]
  131 root      0:00 [kworker/u35:1-e]
  134 root      0:00 [kworker/u37:1-e]
  136 root      0:00 [kworker/u38:1-e]
  138 root      0:00 [kworker/u40:1-e]
  140 root      0:00 [xenbus]
  145 root      0:00 [xenwatch]
  156 root      0:01 [khvcd]
  172 root      0:00 [kworker/7:1-eve]
  221 root      0:00 [kworker/R-mld]
  222 root      0:00 [kworker/R-ipv6_]
  223 root      0:00 [kworker/7:1H-kb]
  224 root      0:00 [kworker/R-kstrp]
  312 root      0:00 [kworker/u40:3-k]
  435 root      0:00 /sbin/syslogd -t -n
  483 root      0:00 [kworker/u40:4-k]
  485 root      0:00 [kworker/4:1-mm_]
  496 root      0:00 [kworker/1:1-eve]
  497 root      0:00 [kworker/2:1-eve]
  498 root      0:00 [kworker/3:1-eve]
  500 root      0:00 [kworker/u41:0]
  501 root      0:00 [kworker/u42:0]
  502 root      0:00 [kworker/u43:0]
  503 root      0:00 [kworker/u44:0]
  504 root      0:00 [kworker/u45:0]
  505 root      0:00 [kworker/u46:0]
  506 root      0:00 [kworker/u47:0]
  507 root      0:00 [kworker/u48:0]
  508 root      0:00 [kworker/u49:0]
  516 root      0:00 [kworker/0:1H-kb]
  535 root      0:00 [kworker/u38:2-k]
  552 root      0:00 [kworker/5:2-eve]
  602 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
  604 root      0:00 [kworker/3:1H-kb]
  611 root      0:00 [kworker/2:1H-kb]
  612 root      0:00 [kworker/1:1H-kb]
  613 root      0:00 [kworker/5:1H]
  654 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
  657 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
  669 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
  670 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
  695 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
  732 root      0:00 [lxc-start]
  735 root      0:00 /sbin/init
  964 root      0:00 [kworker/4:1H-kb]
 1232 root      0:00 lxc-stop -n saphir-container-eset
 1387 root      0:00 [kworker/1:2-eve]
 1394 root      0:00 [kworker/R-ext4-]
 1590 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 1591 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 1733 root      0:00 /sbin/syslogd -t -n
 1850 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
 1898 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 1901 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
 1917 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 1918 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 1971 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
 1994 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 1995 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 2011 root      0:00 [lxc-start]
 2017 root      0:00 /sbin/init
 2180 root      0:00 [kworker/u35:2-e]
 2181 root      0:00 [kworker/2:2-cgr]
 2356 root      0:00 /sbin/syslogd -t -n
 2393 root      0:00 [kworker/u34:2-e]
 2425 root      0:00 [jbd2/xvdg-8]
 2426 root      0:00 [kworker/R-ext4-]
 2464 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 2467 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
 2470 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 2471 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 2526 root      0:00 lxc-stop -n saphir-container-eset
 2717 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
 2745 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
 2753 root      0:00 /sbin/getty 38400 tty1
 2754 root      0:00 /bin/login -- root
 3103 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 3105 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 3106 root      0:00 /sbin/syslogd -t -n
 3184 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
 3232 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
 3296 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 3299 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
 3311 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 3313 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 3337 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
 3381 root      0:00 [lxc-start]
 3397 root      0:00 /sbin/init
 3402 root      0:00 [kworker/u37:2-k]
 3403 root      0:00 -sh
 3413 root      0:00 sshfs -f -o ssh_command=/usr/local/bin/vchan-sftp,noexec,nosuid,nodev,default_permissions,max_read=131072,ro none:/media/usb /media/usb
 3416 root      0:00 vchan-socket-proxy -m client 5 /local/domain/system/vchan/saphir-av-eset/sftp -
 3428 root      0:00 [lxc-start]
 3429 root      0:00 /sbin/init
 4159 root      0:00 /sbin/syslogd -t -n
 4228 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
 4258 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
 4300 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 4303 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
 4339 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
 4362 root      0:00 [lxc-start]
 4365 root      0:00 /sbin/init
 4424 root      0:00 /sbin/syslogd -t -n
 4534 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
 4574 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
 4626 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 4629 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
 4669 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
 4670 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 4672 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 4710 root      0:00 [lxc-start]
 4726 root      0:00 /sbin/init
 4765 root      0:00 [kworker/4:2-eve]
 4797 root      0:00 [kworker/0:2-eve]
 5120 root      0:00 /sbin/syslogd -t -n
 5176 root      0:00 lxc-stop -n saphir-container-eset
 5188 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 5189 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
 5190 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 5219 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
 5261 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 5264 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
 5300 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
 5325 root      0:00 [lxc-start]
 5332 root      0:00 /sbin/init
 5601 root      0:00 [kworker/3:2-mm_]
 5799 root      0:00 /sbin/syslogd -t -n
 5887 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
 5930 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
 5982 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 5989 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
 6004 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 6005 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 6031 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
 6061 root      0:00 [lxc-start]
 6062 root      0:00 /sbin/init
 6088 root      0:00 /sbin/syslogd -t -n
 6157 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
 6187 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
 6231 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 6234 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
 6270 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
 6295 root      0:00 [lxc-start]
 6296 root      0:00 /sbin/init
 6505 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 6506 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 6508 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 6509 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 7063 root      0:00 /sbin/syslogd -t -n
 7132 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
 7162 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
 7167 root      0:00 /sbin/syslogd -t -n
 7204 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 7207 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
 7243 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
 7250 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
 7269 root      0:00 [lxc-start]
 7279 root      0:00 /sbin/init
 7298 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
 7347 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 7352 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
 7364 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 7365 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 7394 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
 7662 root      0:00 [kworker/7:2-eve]
 8048 root      0:00 /sbin/syslogd -t -n
 8117 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
 8147 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
 8191 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 8194 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
 8199 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 8200 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 8230 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
 8259 root      0:00 [lxc-start]
 8260 root      0:00 /sbin/init
 8467 root      0:00 lxc-stop -n saphir-container-eset
 8554 root      0:00 lxc-stop -n saphir-container-eset
 8649 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 8650 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 8675 root      0:00 lxc-stop -n saphir-container-eset
 8729 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 8730 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 8907 root      0:00 lxc-stop -n saphir-container-eset
 8937 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 8938 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 8985 root      0:00 lxc-stop -n saphir-container-eset
 9039 root      0:00 /sbin/syslogd -t -n
 9072 root      0:00 lxc-stop -n saphir-container-eset
 9108 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
 9138 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
 9180 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 9183 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
 9221 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
 9252 root      0:00 [lxc-start]
 9253 root      0:00 /sbin/init
 9336 root      0:00 lxc-stop -n saphir-container-eset
 9350 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 9351 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 9413 root      0:00 lxc-stop -n saphir-container-eset
 9440 root      0:00 [kworker/2:3-eve]
 9501 root      0:00 lxc-stop -n saphir-container-eset
 9559 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 9560 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 9648 root      0:00 [kworker/6:2-cgr]
 9664 root      0:00 lxc-stop -n saphir-container-eset
 9819 root      0:00 lxc-stop -n saphir-container-eset
 9853 root      0:00 lxc-stop -n saphir-container-eset
 9928 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 9929 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 9933 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 9934 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
 9951 root      0:00 lxc-stop -n saphir-container-eset
10040 root      0:00 /sbin/syslogd -t -n
10109 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
10138 root      0:00 lxc-stop -n saphir-container-eset
10139 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
10181 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
10184 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
10220 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
10250 root      0:00 [lxc-start]
10251 root      0:00 /sbin/init
10284 root      0:00 lxc-stop -n saphir-container-eset
10295 root      0:00 lxc-stop -n saphir-container-eset
10413 root      0:00 lxc-stop -n saphir-container-eset
10553 root      0:00 [kworker/u33:2-k]
10659 root      0:00 lxc-stop -n saphir-container-eset
10664 root      0:00 lxc-stop -n saphir-container-eset
10735 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
10736 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
10748 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
10749 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
10751 root      0:00 lxc-stop -n saphir-container-eset
10775 root      0:00 lxc-stop -n saphir-container-eset
10918 root      0:00 lxc-stop -n saphir-container-eset
10933 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
10934 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
10940 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
10941 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
11042 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
11043 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
11048 root      0:00 /sbin/syslogd -t -n
11108 root      0:00 lxc-stop -n saphir-container-eset
11117 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
11147 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
11187 root      0:00 lxc-stop -n saphir-container-eset
11195 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
11198 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
11228 root      0:00 lxc-stop -n saphir-container-eset
11246 root      0:00 [lxc-start]
11247 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
11249 root      0:00 /sbin/init
11279 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
11280 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
11286 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
11287 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
11365 root      0:00 lxc-stop -n saphir-container-eset
11391 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
11392 root      0:00 /usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
11540 root      0:00 lxc-stop -n saphir-container-eset
11588 root      0:00 lxc-stop -n saphir-container-eset
11653 root      0:00 ps ax
12090 root      0:00 /sbin/syslogd -t -n
12163 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
12193 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
12235 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
12238 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
12274 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
12296 root      0:00 [lxc-start]
12297 root      0:00 /sbin/init
13141 root      0:00 /sbin/syslogd -t -n
13214 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
13246 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
13288 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
13291 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
13327 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
13351 root      0:00 [lxc-start]
13360 root      0:00 /sbin/init
14198 root      0:00 /sbin/syslogd -t -n
14273 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
14307 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
14349 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
14352 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
14388 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
14414 root      0:00 [lxc-start]
14415 root      0:00 /sbin/init
15271 root      0:00 /sbin/syslogd -t -n
15346 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
15376 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
15418 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
15421 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
15457 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
15485 root      0:00 [lxc-start]
15486 root      0:00 /sbin/init
16344 root      0:00 /sbin/syslogd -t -n
16419 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
16451 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
16495 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
16498 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
16534 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
16564 root      0:00 [lxc-start]
16568 root      0:00 /sbin/init
17429 root      0:00 /sbin/syslogd -t -n
17504 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
17582 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
17585 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
17621 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
17651 root      0:00 [lxc-start]
17652 root      0:00 /sbin/init
18517 root      0:00 /sbin/syslogd -t -n
18596 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
18672 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
18675 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
18713 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
18747 root      0:00 [lxc-start]
18754 root      0:00 /sbin/init
19657 root      0:00 /sbin/syslogd -t -n
19734 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
19766 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
19815 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
19818 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
19860 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
19891 root      0:00 [lxc-start]
19898 root      0:00 /sbin/init
20764 root      0:00 /sbin/syslogd -t -n
20839 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
20879 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
20921 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
20924 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
20974 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
21020 root      0:00 [lxc-start]
21029 root      0:00 /sbin/init
21919 root      0:00 /sbin/syslogd -t -n
21996 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
22059 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
22101 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
22104 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
22140 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
22182 root      0:00 [lxc-start]
22197 root      0:00 /sbin/init
23128 root      0:00 /sbin/syslogd -t -n
23203 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
23242 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
23317 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
23320 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
23358 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
23394 root      0:00 [lxc-start]
23398 root      0:00 /sbin/init
23602 root      0:00 [kworker/5:3]
23854 root      0:00 [kworker/6:3]
24315 root      0:00 /sbin/syslogd -t -n
24423 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
24457 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
24501 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
24504 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
24544 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
24583 root      0:00 [lxc-start]
24584 root      0:00 /sbin/init
25520 root      0:00 /sbin/syslogd -t -n
25607 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
25647 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
25691 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
25694 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
25730 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
25765 root      0:00 [lxc-start]
25770 root      0:00 /sbin/init
26713 root      0:00 /sbin/syslogd -t -n
26792 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
26824 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
26872 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
26875 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
26913 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
26958 root      0:00 [lxc-start]
26967 root      0:00 /sbin/init
27927 root      0:00 /sbin/syslogd -t -n
28008 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
28039 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
28085 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
28088 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
28124 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
28160 root      0:00 [lxc-start]
28163 root      0:00 /sbin/init
29167 root      0:00 /sbin/syslogd -t -n
29244 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
29278 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
29327 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
29330 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
29370 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
29406 root      0:00 [lxc-start]
29409 root      0:00 /sbin/init
30407 root      0:00 /sbin/syslogd -t -n
30484 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
30518 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
30562 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
30565 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
30605 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
30650 root      0:00 [lxc-start]
30655 root      0:00 /sbin/init
31666 root      0:00 /sbin/syslogd -t -n
31743 root      0:00 /usr/bin/python3 /usr/lib/saphir/bin/av-controller.py
31779 root      0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-direct-mount.py
31827 root      0:00 /usr/bin/socat TCP-LISTEN:18860,bind=127.0.0.1,fork,reuseaddr EXEC:/usr/bin/vchan-socket-proxy -m client 0 /local/domain/system/vchan/saphir-av-eset/msg -
31830 mosquitt  0:00 /usr/sbin/mosquitto -c /usr/lib/safecor/etc/mosquitto.conf
31875 svc-rest  0:00 /usr/bin/python3 /usr/lib/safecor/bin/start-restart-monitor.py
31917 root      0:00 [lxc-start]
31926 root      0:00 /sbin/init
```