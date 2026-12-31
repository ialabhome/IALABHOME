# IALABHOME

[English](README.md) · [Español](README.es.md) · **Português (Brasil)**

Sua casa inteligente, fácil. Luzes, tomadas, persianas, sensores, ar-condicionado, câmeras, energia solar e avisos, com seu próprio painel, automações escritas em português, inglês ou espanhol, e um diagnóstico que diz o que está falhando e como resolver. Funciona localmente, sem nuvem; a nuvem é opcional.

O IALABHOME funciona de forma independente, sem precisar do Home Assistant. Se você vem do Home Assistant, ele pode importar sua casa a partir de um backup.

Aqui está **todo o código-fonte**, para ler e auditar antes de instalar qualquer coisa. A imagem de instalação fica em [Releases](../../releases).

## Instalar

### Pelo pendrive (o mais fácil)

Em [Releases](../../releases) está o `IALABHOME-PC.img`. Ele instala o Debian 13 com o IALABHOME por cima, sozinho e sem mexer em arquivos.

**ATENÇÃO: a instalação APAGA TODO o disco do PC.** Use um PC dedicado só à casa.

Grave com o [Raspberry Pi Imager](https://www.raspberrypi.com/software/) («Usar personalizado») ou o [balenaEtcher](https://etcher.balena.io/), num pendrive de 2 GB ou mais.

```
1. (Opcional) Abra o ialabhome.txt com o Bloco de Notas: Wi-Fi e senha. Com cabo de rede não é necessário.
2. Conecte o pendrive, ligue o PC, entre no menu de inicialização (geralmente F7, F11, F12 ou ESC)
   e escolha o pendrive. Aparece um menu: "Instalar IALABHOME neste PC (APAGA todo o disco)". Pressione Enter.
   Quando o PC reiniciar, retire o pendrive. Se deixar conectado, o menu aparece de novo e após 5 segundos
   inicia o sistema instalado ("Não instalar"): nada é apagado.
   Vem do Home Assistant? Faça um backup lá (Configurações > Sistema > Backups),
   salve o arquivo .tar em OUTRO pendrive e deixe-o conectado ao ligar o aparelho. O IALABHOME
   o encontra sozinho e, ao terminar, oferece trazer a casa inteira.
3. Instala sozinho. Precisa de internet. Leva de 15 a 40 minutos, dependendo do aparelho.
4. Quando terminar, no celular ou num PC da casa abra:  http://ialabhome.local:8124
```

Usuário do aparelho: `casa` (senha: a do `ialabhome.txt`). Requer um PC de 64 bits com inicialização UEFI.

### A partir do código

**Linux** (Debian 12/13, Ubuntu 24.04+, Linux Mint 22, Raspberry Pi OS 64 bits):

    sudo ZONA=America/Sao_Paulo sh linux/instalar.sh

(`ZONA` é o seu fuso horário, por exemplo `ZONA=America/Sao_Paulo` ou `ZONA=Europe/Lisbon`.)

**Windows** (com Python 3.11+ e Node 20+): clique duas vezes em `windows\IALABHOME.bat`.

Mais detalhes (em espanhol) no [LEEME.md](LEEME.md).

## Atualizações

A partir da versão 2026.12.31, o IALABHOME se atualiza em **Ajustes → Atualizações**. Baixa daqui só os arquivos que mudaram, confere cada um e, se a versão nova não iniciar, volta sozinho para a anterior. Os dados da casa não são tocados. Você escolhe se ele avisa, se coloca sozinho em um horário ou se não procura.

Versões anteriores: execute isto uma única vez no computador da casa (mantém todos os seus dados):

```sh
curl -L https://github.com/ialabhome/IALABHOME/archive/refs/tags/v2026.12.31.2.tar.gz | tar xz -C /tmp
sudo sh /tmp/IALABHOME-2026.12.31.2/linux/instalar.sh
```

## Como escrever automações

O motor de frases gosta de frases curtas e diretas, como uma anotação rápida: qual aparelho, qual estado, quanto tempo e o que fazer. Sem palavras de enfeite. Se não entender algo, ele avisa em vez de adivinhar.

    movimento corredor ligado liga luz corredor
    pir escritorio desligado 5 minutos desliga luz cozinha
    porta entrada aberta liga luz corredor
    8:00 abre persiana quarto

Use os nomes dos aparelhos como estão na sua casa.

## Como é feito

| Pasta | O que é |
|---|---|
| `ialabhome.py` | A inicialização: carrega a casa, as integrações e a web. |
| `home/` | O núcleo em Python: aparelhos, automações, painel, energia, avisos, diagnóstico e cada integração. |
| `home/motor_hass.py`, `puente_motor/` | O motor de integrações: usa as integrações do Home Assistant por dentro, sem que o usuário veja o Home Assistant. |
| `escritas/` | O motor de frases (Dart): interpreta automações escritas em linguagem natural. Sua arquitetura é inspirada na filosofia de programação do COBOL: ler, identificar, classificar, interpretar e executar com regras determinísticas. Funciona totalmente offline, sem IA generativa. Seu vocabulário está em `escritas/vocabulario/`. Muda a linguagem de programação, mas a filosofia continua a mesma: lógica, precisão e resultados previsíveis. |
| `web/` | A interface: painel, editor, configurações, tablet de parede e as versões em inglês e português (`web/idiomas/`). |
| `broker/` | O servidor MQTT próprio (Node). |
| `zigbee/` | Zigbee2MQTT, para o coordenador Zigbee por USB ou pela rede. |
| `mapas/inversores/` | Os registradores de cada inversor (Deye, Sofar, Pylontech, INVT…) para lê-los por Modbus. |
| `linux/`, `windows/` | Instaladores e serviços. |
| `apps/movil/` | O app do celular (Flutter): painel, avisos e voz. |
| `apps/tablet/` | O app do tablet de parede (Android, Kotlin). |
| `tests/` | Os testes, com simuladores de rede e de inversor. Não precisam de aparelhos reais. |

Integrações próprias em `home/`: Zigbee (`z2m.py`, `buscar_zigbee.py`), Tuya local (`tuya_lan.py`), Broadlink (`broadlink_ir.py`), Midea (`midea.py`), Sonoff/eWeLink (`ewelink.py`, `sonoff.py`), Philips Hue (`hue.py`), câmeras ONVIF (`onvif.py`, `camaras.py`), inversores por Modbus e Voltronic (`inversor.py`, `modbus.py`, `voltronic.py`), SolarAssistant (`solar_assistant.py`), estações meteorológicas (`estacion.py`), Alexa (`alexa.py`), Telegram (`avisos.py`) e voz (`voz.py`).

O código em si (nomes, comentários) está escrito em espanhol.

## Testes

    pip install -r requirements.txt pytest
    python -m pytest tests

## O que não está neste repositório

- **Os APKs e a imagem do pendrive:** são gerados a partir deste código e ficam em [Releases](../../releases).
- **`home/tuya_nube/motor/`:** a assinatura da nuvem da Tuya usa uma biblioteca da Tuya com copyright próprio, que não pode ser redistribuída. Sem ela o IALABHOME funciona igual com a Tuya local; só falta a conta da nuvem da Tuya.
- **As chaves de assinatura dos apps:** cada um assina os seus.

## Manual

- [Português (Brasil)](manual/IALABHOME-Portugues-Brasil.pdf)
- [English](manual/IALABHOME-English.pdf)
- [Español](manual/IALABHOME-Espanol.pdf)
- [Os três idiomas num PDF](manual/IALABHOME-3-idiomas.pdf)

## Licença

Copyright (C) 2026 os autores do IALABHOME.

O IALABHOME é software livre sob a **GPL-3.0** (texto completo em [LICENSE](LICENSE)): pode ser usado gratuitamente, copiado, estudado e melhorado. Quem o distribuir, modificado ou não, deve manter este aviso de autoria e entregar o código com a mesma licença: não pode apresentá-lo como obra própria nem fechá-lo. É oferecido sem nenhuma garantia.

As peças de terceiros que ele usa, cada uma com sua licença, estão em [LICENCIAS.md](LICENCIAS.md).
