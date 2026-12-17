"""Núcleo de impresión (etapa 9.1): documento neutro → renderizador → backend.

    contenido   documento.py       Documento neutro (líneas con atributos), sin bytes ni anchos
    formato     renderizadores.py  ESC/POS (bytes) y texto plano (str); más protocolos se registran aparte
    transporte  base.py/registro.py  interfaz común de backends y su registro
    servicio    servicio.py        único punto de entrada: imprimir_comprobante()

La lógica de ventas no importa ningún backend. En 9.1 NO hay backends reales (los de Windows, red, USB y serie llegan en
9.2 y 9.3); el mecanismo actual de impresión (caja/impresion.py) sigue siendo el que usa la pantalla.
"""
