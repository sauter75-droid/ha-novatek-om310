# Панель управления Новатек ОМ-310 для Home Assistant и Wiren Board

Репозиторий содержит локальное приложение Home Assistant (`novatek_om310_panel`) и шаблон драйвера `wb-mqtt-serial` (`templates/config-novatek-om310.json`) для трехфазного ограничителя мощности Новатек-Электро ОМ-310.

## Способ 1. Установка через Магазин приложений Home Assistant

1. Откройте в Home Assistant: `Настройки`, `Приложения`, `Магазин приложений`.
2. Нажмите три точки в правом верхнем углу и выберите `Репозитории`.
3. Вставьте адрес `https://github.com/sauter75-droid/ha-novatek-om310` и нажмите `Добавить`.
4. Выберите **Панель управления ОМ-310**, нажмите `Установить`, включите `Показывать на боковой панели` и запустите.

## Способ 2. Установка одной командой с контроллера Wiren Board

```bash
# Публикация устройства ОМ-310 в Home Assistant по MQTT и загрузка аддона по Samba
curl -fsSL https://raw.githubusercontent.com/sauter75-droid/ha-novatek-om310/main/install.sh | bash
```
