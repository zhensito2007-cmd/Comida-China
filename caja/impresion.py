"""Impresión directa en una impresora térmica USB (ESC/POS).
Solo funciona si Django corre en el computador al que está conectada la impresora."""


class ErrorImpresora(Exception):
    pass


def imprimir(texto, config):
    try:
        vid, pid = int(config.imp_vid.strip(), 16), int(config.imp_pid.strip(), 16)
    except ValueError:
        raise ErrorImpresora("La impresora USB no está configurada (Vendor ID y Product ID en Configuración).")
    try:
        from escpos.printer import Usb
        p = Usb(vid, pid)
        p.text(texto + "\n\n")
        p.cut()
    except Exception as e:  # sin impresora, sin permisos, sin libusb...
        raise ErrorImpresora(f"No se pudo imprimir: {e}")
