"""
Publicaciones de la cuenta de MercadoLibre que NO son de la tienda Deleite
(ventas personales de Lucas, articulos usados, etc.). Se excluyen de todo el
pipeline: base_ventas, base_envios (y por ende P&L/dashboard), stock_valorizado,
publicaciones_recibis (y por ende balance_salida) y check_productos_sin_costo.

Para agregar otra: sumar el item_id (MLA...) con un comentario de que es y
cuando lo pidio Lucas. Las ordenes de estos items que ya esten guardadas en
base_ventas.json/base_envios.json se borran la proxima vez que se recalculen
(compute_base_*.py) -- o a mano, ver sacar_items_fuera_de_tienda().
"""

ITEMS_FUERA_DE_TIENDA = {
    'MLA2304012475': 'Apple iPhone 13 Pro 128 GB Grafito -- venta personal (pedido de Lucas, 2026-12-02)',
    'MLA2326055771': 'Cafetera Nespresso Essenza Mini C30 -- por fuera de la tienda (pedido de Lucas, 2026-12-02)',
}


def es_fuera_de_tienda(item_id):
    return item_id in ITEMS_FUERA_DE_TIENDA


def sacar_items_fuera_de_tienda(base, nombre):
    """Borra de un dict {order_id: row} (base_ventas/base_envios) las filas
    cuyo item_id esta en la lista. Devuelve los order_ids borrados."""
    borrar = [oid for oid, r in base.items() if r.get('item_id') in ITEMS_FUERA_DE_TIENDA]
    for oid in borrar:
        print(f'  orden {oid}: item {base[oid]["item_id"]} fuera de la tienda -- se elimina de {nombre}')
        del base[oid]
    return borrar
