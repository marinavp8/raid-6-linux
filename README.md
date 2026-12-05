# RAID 6 en Linux sobre QEMU/KVM, configurado con Ansible

Reproduce la práctica "crear un RAID 6 en Linux" (redes Plus) en una VM QEMU/KVM
del host `192.168.1.16`. En el vídeo se usa VirtualBox; aquí los discos se añaden con QEMU.

```
Mac (Ansible) ──ssh jviejo──▶ 192.168.1.16 (Ubuntu 26.04, KVM)
                                └─ systemd: raid6-lab.service → qemu-system-x86_64
                                     └─ VM Ubuntu 24.04 (SSH en 127.0.0.1:2226 del host)
                                          sda      sistema
                                          sdb..sdf RAID 6 → /dev/md0 → /mnt/raid6
                                          sdg      reserva (hot spare)
```

- **Acceso:** usuario `jviejo` con la clave `~/.ssh/cc`. El usuario `joseviejo` rechaza esa clave.
- **Sin libvirt:** la red es en modo usuario, así que no se crean bridges ni reglas de firewall en el host.
- **Sin discos físicos:** los discos del RAID son ficheros qcow2 en `/var/lib/raid6-lab/`.

## Uso

```bash
ansible-playbook site.yml                       # todo: VM + RAID + pruebas
ansible-playbook playbooks/01-host-vm.yml       # solo hipervisor y VM
ansible-playbook playbooks/02-raid.yml          # solo RAID, ext4 y persistencia
ansible-playbook playbooks/03-pruebas.yml       # pruebas (provoca fallos y reinicia la VM)
python3 scripts/generar_html.py                 # regenera escenas.html
ansible-playbook playbooks/99-destruir.yml      # borra la VM y sus discos
```

`01` y `02` son idempotentes (segunda ejecución con `changed=0`).
`03` sobrescribe las evidencias. `escenas.html` describe la primera ejecución sobre un
laboratorio limpio: en ejecuciones posteriores los discos cambian de papel y los dibujos
pueden no coincidir con las salidas.

### Entrar a mano

```bash
# hipervisor
ssh -i ~/.ssh/cc jviejo@192.168.1.16

# VM (saltando por el hipervisor)
ssh -i ~/.ssh/cc -o ProxyCommand="ssh -i ~/.ssh/cc -W %h:%p jviejo@192.168.1.16" \
    -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -p 2226 ubuntu@127.0.0.1
```

## Comandos usados

Los ejecutan los playbooks; aquí están en forma manual.

### 0. Comprobaciones previas (hipervisor)

```bash
ls -l /dev/kvm
egrep -c "(vmx|svm)" /proc/cpuinfo
lsblk
ss -ltn
```

### 1. Hipervisor y VM

```bash
sudo apt update
sudo apt install --no-install-recommends qemu-system-x86 qemu-utils cloud-image-utils
sudo install -d -o jviejo -m 750 /var/lib/raid6-lab
cd /var/lib/raid6-lab

# imagen base (verificar con SHA256SUMS)
wget -O base.img https://cloud-images.ubuntu.com/noble/current/noble-server-cloudimg-amd64.img

qemu-img create -f qcow2 -b $PWD/base.img -F qcow2 os.qcow2 10G
for i in 1 2 3 4 5 6; do qemu-img create -f qcow2 disk$i.qcow2 1G; done   # discos del RAID
cloud-localds seed.img user-data meta-data                                # usuario y clave pública
```

Arranque (es lo que hace la unidad [`raid6-lab.service`](templates/raid6-lab.service.j2)):

```bash
qemu-system-x86_64 -name raid6-lab -machine q35,accel=kvm -cpu host -smp 2 -m 2048 \
  -display none -serial file:console.log -monitor unix:monitor.sock,server,nowait \
  -device virtio-scsi-pci,id=scsi0 \
  -drive file=os.qcow2,if=none,id=os,format=qcow2 \
  -device scsi-hd,drive=os,bus=scsi0.0,scsi-id=0,bootindex=1 \
  -drive file=disk1.qcow2,if=none,id=d1,format=qcow2 \
  -device scsi-hd,drive=d1,bus=scsi0.0,scsi-id=1,serial=RAID6DISK1 \
  `# ... igual para disk2..disk6` \
  -drive file=seed.img,if=virtio,format=raw,readonly=on \
  -netdev user,id=n0,hostfwd=tcp:127.0.0.1:2226-:22 -device virtio-net-pci,netdev=n0

sudo systemctl daemon-reload
sudo systemctl enable --now raid6-lab
```

### 2. Particiones (dentro de la VM, como root)

```bash
lsblk
fdisk /dev/sdb          # n, p, 1, Intro, Intro, t, fd, w
for d in c d e f g; do sfdisk -d /dev/sdb | sfdisk /dev/sd$d; done
```

### 3. Crear el RAID 6

```bash
apt update && apt install mdadm
mdadm --create --verbose /dev/md0 --level=6 --raid-devices=5 \
      /dev/sdb1 /dev/sdc1 /dev/sdd1 /dev/sde1 /dev/sdf1
watch -n1 cat /proc/mdstat
mdadm --wait /dev/md0
mdadm --detail /dev/md0
mdadm --examine /dev/sd[b-f]1
```

### 4. Sistema de ficheros

```bash
mkfs.ext4 /dev/md0
mkdir /mnt/raid6
mount /dev/md0 /mnt/raid6
df -h
echo "Prueba RAID 6 - redesplus" > /mnt/raid6/redesplus.txt
dd if=/dev/urandom of=/mnt/raid6/aleatorio.bin bs=1M count=200
cd /mnt/raid6 && sha256sum redesplus.txt aleatorio.bin > /root/raid6.sha256
```

### 5. Persistencia

```bash
mdadm --detail --scan >> /etc/mdadm/mdadm.conf
update-initramfs -u
echo '/dev/md0 /mnt/raid6 ext4 defaults,nofail 0 0' >> /etc/fstab
```

### 6. Reserva, fallo y reemplazo

```bash
mdadm --add /dev/md0 /dev/sdg1                 # hot spare
mdadm --manage /dev/md0 --fail /dev/sdd1       # fallo forzado
cat /proc/mdstat                               # sdg1 reconstruyéndose
cd /mnt/raid6 && sha256sum -c /root/raid6.sha256
mdadm --manage /dev/md0 --remove /dev/sdd1
mdadm --zero-superblock /dev/sdd1
mdadm --manage /dev/md0 --add /dev/sdd1        # vuelve como reserva
reboot
```

Para poder capturar la reconstrucción a medias (con 1 GiB dura segundos) las pruebas la frenan:

```bash
sysctl -w dev.raid.speed_limit_max=40000       # KiB/s; después se restaura a 200000
```

## Evidencias

| Fichero | Qué demuestra |
|---|---|
| [01-discos](evidencias/01-discos.txt) | 6 discos, particiones tipo `fd` |
| [02-array](evidencias/02-array.txt) | RAID 6, 5 activos, `[UUUUU]` |
| [03-datos](evidencias/03-datos.txt) | ext4 montado (2.9G) y checksums de referencia |
| [04-spare](evidencias/04-spare.txt) | `sdg1` como reserva |
| [05-fallo](evidencias/05-fallo.txt) | `sdd1` faulty, `sdg1` reconstruyendo al 30.7%, datos OK |
| [06-reconstruido](evidencias/06-reconstruido.txt) | Array de nuevo `[UUUUU]` |
| [07-reemplazo](evidencias/07-reemplazo.txt) | `sdd1` retirado y devuelto como reserva |
| [08-doble-fallo](evidencias/08-doble-fallo.txt) | Dos discos caídos `[__UUU]`, datos OK (extra) |
| [09-reinicio](evidencias/09-reinicio.txt) | Automontaje y datos intactos tras reiniciar |
| [10-host](evidencias/10-host.txt) | Servicio activo; Firecracker sigue en marcha |
| [ejecución](evidencias/ansible-ejecucion.log) / [idempotencia](evidencias/ansible-idempotencia.log) | Salida de Ansible |

En cada fichero aparecen primero todos los comandos (`$`) y después su salida conjunta.

**Escenas animadas:** abrir [`escenas.html`](escenas.html) en el navegador (flechas ← →).
El dibujo de bloques y la barra de progreso son ilustrativos; el texto de terminal es el real.

## Notas y diferencias con el vídeo

- El vídeo dice que RAID 6 necesita mínimo 5 discos; **el mínimo es 4**. Se usan 5 como en la práctica.
- Capacidad útil: (5 − 2) × 1 GiB ≈ 3 GiB. La reserva no suma capacidad.
- `fstab` lleva `nofail` para que un array roto no bloquee el arranque.
- La línea `ARRAY` se guarda en un bloque marcado (no con `>>`) para no duplicarla, y sin `spares=`.
- Las letras `sdX` pueden no seguir el orden de los discos QEMU y cambiar entre arranques
  (se ve en `01` y `09`). `md` identifica los miembros por su superbloque, así que no afecta.
- El tipo de partición `fd` es el de la práctica; con metadatos 1.2 el ensamblado no depende de él.
- RAID no es una copia de seguridad.
