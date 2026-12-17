-- =====================================================================
--  RG LED · Base de datos de productos (PostgreSQL 12 o superior)
--  Fuente: Catálogo RG Led 2026 (58 productos, 172 variantes con código de barras EAN-13 interno).
--  Uso:   createdb rg_led
--         psql -d rg_led -f rg_led_postgres.sql
--  El script es re-ejecutable, pero borra y vuelve a crear las tablas (se pierden los conteos capturados).
-- =====================================================================
SET client_encoding = 'UTF8';

DROP VIEW  IF EXISTS v_resumen_categorias, v_inventario, v_variantes;
DROP TABLE IF EXISTS movimientos, variantes, productos, subcategorias, categorias CASCADE;  -- movimientos la crea la app de inventario
DROP SEQUENCE IF EXISTS seq_ean_interno;
DROP FUNCTION IF EXISTS ean13_interno(bigint);
DROP FUNCTION IF EXISTS ean13_digito_verificador(text);

-- ---------------------------------------------------------------- códigos de barras EAN-13 internos
-- Formato: '20' + consecutivo de 10 dígitos + dígito verificador. El prefijo 20 pertenece al rango que GS1
-- reserva para uso interno de cada negocio: no son códigos oficiales y solo valen dentro de RG Led.
CREATE FUNCTION ean13_digito_verificador(base12 text) RETURNS int
LANGUAGE sql IMMUTABLE STRICT AS $$
    SELECT (10 - (sum(substr(base12, i, 1)::int * CASE WHEN i % 2 = 1 THEN 1 ELSE 3 END) % 10)) % 10
    FROM generate_series(1, 12) AS i
$$;

CREATE FUNCTION ean13_interno(n bigint) RETURNS text
LANGUAGE sql IMMUTABLE STRICT AS $$
    SELECT b || ean13_digito_verificador(b) FROM (SELECT '20' || lpad(n::text, 10, '0') AS b) AS t
$$;

CREATE SEQUENCE seq_ean_interno;

-- ---------------------------------------------------------------- tablas
CREATE TABLE categorias (
    id      smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre  text     NOT NULL UNIQUE,
    prefijo char(3)  NOT NULL UNIQUE          -- prefijo del código ITEM (PEL, BAS, ...)
);

CREATE TABLE subcategorias (
    id           smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    categoria_id smallint NOT NULL REFERENCES categorias(id),
    nombre       text     NOT NULL,
    UNIQUE (categoria_id, nombre)
);

CREATE TABLE productos (
    item              varchar(6) PRIMARY KEY CHECK (item ~ '^[A-Z]{3}-[0-9]{2}$'),
    nombre            text     NOT NULL,
    subcategoria_id   smallint NOT NULL REFERENCES subcategorias(id),
    descripcion       text,
    base_socket       text,                    -- T10, 1157, H4, N/A...
    num_leds          smallint CHECK (num_leds > 0),
    caracteristica    text,
    medida            text,
    voltaje           text,
    unidad_venta      text     NOT NULL CHECK (unidad_venta IN ('pza','par','juego','rollo','tira')),
    piezas_por_unidad smallint NOT NULL DEFAULT 1 CHECK (piezas_por_unidad > 0),
    precio_venta      numeric(10,2) NOT NULL CHECK (precio_venta >= 0),   -- MXN por unidad de venta
    precio_mayoreo    numeric(10,2) CHECK (precio_mayoreo >= 0),
    costo             numeric(10,2) CHECK (costo >= 0),
    stock_minimo      integer  NOT NULL DEFAULT 10 CHECK (stock_minimo >= 0),  -- piezas por modelo
    pagina_catalogo   smallint,
    notas             text,
    activo            boolean  NOT NULL DEFAULT true,
    creado_en         timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE variantes (
    codigo      varchar(9) PRIMARY KEY CHECK (codigo ~ '^[A-Z]{3}-[0-9]{2}-[0-9]{2}$'),
    item        varchar(6) NOT NULL REFERENCES productos(item) ON UPDATE CASCADE ON DELETE CASCADE,
    variante    text       NOT NULL,           -- color, medida o base
    codigo_barras varchar(13) NOT NULL UNIQUE      -- EAN-13 interno; se asigna solo si no se indica
        DEFAULT ean13_interno(nextval('seq_ean_interno'))
        CHECK (codigo_barras ~ '^[0-9]{13}$'
               AND ean13_digito_verificador(left(codigo_barras, 12)) = right(codigo_barras, 1)::int),
    codigo_barras_proveedor varchar(20),           -- código del empaque del proveedor, si lo trae
    existencias integer    CHECK (existencias >= 0),   -- NULL = aún sin conteo (piezas sueltas, no pares)
    UNIQUE (item, variante)
);

CREATE INDEX idx_productos_subcategoria ON productos(subcategoria_id);
CREATE INDEX idx_variantes_item ON variantes(item);
CREATE INDEX idx_variantes_barras_proveedor ON variantes(codigo_barras_proveedor)
    WHERE codigo_barras_proveedor IS NOT NULL;

-- ---------------------------------------------------------------- vistas
CREATE VIEW v_variantes AS
SELECT v.codigo, v.item, p.nombre AS producto, c.nombre AS categoria, v.variante,
       v.codigo_barras, v.codigo_barras_proveedor, v.existencias
FROM variantes v
JOIN productos p      ON p.item = v.item
JOIN subcategorias s  ON s.id = p.subcategoria_id
JOIN categorias c     ON c.id = s.categoria_id;

CREATE VIEW v_inventario AS
SELECT p.item,
       p.nombre,
       c.nombre AS categoria,
       s.nombre AS subcategoria,
       string_agg(v.variante, ', ' ORDER BY v.codigo) AS colores_variantes,
       p.unidad_venta,
       p.piezas_por_unidad,
       p.precio_venta,
       p.precio_mayoreo,
       p.costo,
       CASE WHEN p.costo IS NOT NULL AND p.precio_venta > 0
            THEN round((p.precio_venta - p.costo) / p.precio_venta * 100, 1) END AS margen_pct,
       COALESCE(sum(v.existencias), 0)::int AS existencias,
       p.stock_minimo,
       CASE WHEN count(v.existencias) = 0                                THEN 'Sin conteo'
            WHEN COALESCE(sum(v.existencias), 0) < p.stock_minimo        THEN 'Reordenar'
            ELSE 'OK' END AS estado,
       p.pagina_catalogo,
       p.notas
FROM productos p
JOIN subcategorias s ON s.id = p.subcategoria_id
JOIN categorias c    ON c.id = s.categoria_id
LEFT JOIN variantes v ON v.item = p.item
WHERE p.activo
GROUP BY p.item, c.nombre, s.nombre;

CREATE VIEW v_resumen_categorias AS
SELECT categoria, subcategoria,
       count(*)                                 AS modelos,
       sum(existencias)                         AS existencias,
       count(*) FILTER (WHERE estado = 'Reordenar') AS modelos_por_reordenar
FROM v_inventario
GROUP BY categoria, subcategoria
ORDER BY categoria, subcategoria;

-- ---------------------------------------------------------------- datos
BEGIN;

INSERT INTO categorias (nombre, prefijo) VALUES
    ('Focos pellizco (T5 / T10)', 'PEL'),
    ('Focos de base (1141 / 1157 / 7507 / 7443 / 3157)', 'BAS'),
    ('Luz interior (festón)', 'LIN'),
    ('Faros LED', 'FAR'),
    ('Iluminación auxiliar y decorativa', 'AUX'),
    ('Cargadores USB', 'USB'),
    ('Interruptores y botones', 'INT');

INSERT INTO subcategorias (categoria_id, nombre) VALUES
    ((SELECT id FROM categorias WHERE prefijo = 'PEL'), 'T10 estándar'),
    ((SELECT id FROM categorias WHERE prefijo = 'PEL'), 'T5 / tablero'),
    ((SELECT id FROM categorias WHERE prefijo = 'PEL'), 'T10 estrobo'),
    ((SELECT id FROM categorias WHERE prefijo = 'PEL'), 'T10 RGB con control'),
    ((SELECT id FROM categorias WHERE prefijo = 'PEL'), 'T10 Canbus'),
    ((SELECT id FROM categorias WHERE prefijo = 'PEL'), 'T10 mazorca'),
    ((SELECT id FROM categorias WHERE prefijo = 'BAS'), 'Plano (9 LED)'),
    ((SELECT id FROM categorias WHERE prefijo = 'BAS'), 'Mazorca (45 LED)'),
    ((SELECT id FROM categorias WHERE prefijo = 'BAS'), 'Estrobo'),
    ((SELECT id FROM categorias WHERE prefijo = 'LIN'), 'Estándar'),
    ((SELECT id FROM categorias WHERE prefijo = 'LIN'), 'Canbus'),
    ((SELECT id FROM categorias WHERE prefijo = 'LIN'), 'Bicolor'),
    ((SELECT id FROM categorias WHERE prefijo = 'FAR'), 'Moto (H4 / H6)'),
    ((SELECT id FROM categorias WHERE prefijo = 'FAR'), 'Auto (por par)'),
    ((SELECT id FROM categorias WHERE prefijo = 'AUX'), 'Ojo de águila'),
    ((SELECT id FROM categorias WHERE prefijo = 'AUX'), 'Barra LED'),
    ((SELECT id FROM categorias WHERE prefijo = 'AUX'), 'Módulos LED'),
    ((SELECT id FROM categorias WHERE prefijo = 'AUX'), 'Tiras LED'),
    ((SELECT id FROM categorias WHERE prefijo = 'AUX'), 'Faros auxiliares'),
    ((SELECT id FROM categorias WHERE prefijo = 'USB'), 'Impermeable'),
    ((SELECT id FROM categorias WHERE prefijo = 'USB'), 'Con LED'),
    ((SELECT id FROM categorias WHERE prefijo = 'INT'), 'Apagador cuadrado'),
    ((SELECT id FROM categorias WHERE prefijo = 'INT'), 'Interruptor momentáneo'),
    ((SELECT id FROM categorias WHERE prefijo = 'INT'), 'Apagador redondo'),
    ((SELECT id FROM categorias WHERE prefijo = 'INT'), 'Botón push');

INSERT INTO productos
    (item, nombre, subcategoria_id, descripcion, base_socket, num_leds, caracteristica, medida, voltaje,
     unidad_venta, piezas_por_unidad, precio_venta, pagina_catalogo, notas)
VALUES
    ('PEL-01', 'T10 Pellizco 2 LED 0158 Corto', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'PEL' AND s.nombre = 'T10 estándar'), 'Foco LED de pellizco T10 con 2 LEDs, formato corto (ref. 0158).', 'T10', 2, 'Estándar', NULL, 'No indicado', 'pza', 1, 11, 2, NULL),
    ('PEL-02', 'T10 Pellizco Largo 6 LED', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'PEL' AND s.nombre = 'T10 estándar'), 'Foco LED de pellizco T10 largo con 6 LEDs.', 'T10', 6, 'Estándar, largo', NULL, 'No indicado', 'pza', 1, 14, 2, NULL),
    ('PEL-03', 'T5 Pellizco Mini para tablero (arroz)', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'PEL' AND s.nombre = 'T5 / tablero'), 'Foco LED T5 mini tipo arroz para tablero.', 'T5', NULL, 'Mini (arroz)', NULL, 'No indicado', 'pza', 1, 4, 2, NULL),
    ('PEL-04', 'Foco LED con base para tablero', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'PEL' AND s.nombre = 'T5 / tablero'), 'Foco LED con base para tablero.', 'Con base (tablero)', NULL, 'Con base', NULL, 'No indicado', 'pza', 1, 10, 2, 'El catálogo no indica el tipo de base.'),
    ('PEL-05', 'T5 Pellizco Mini Canbus', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'PEL' AND s.nombre = 'T5 / tablero'), 'Foco LED T5 mini versión Canbus.', 'T5', NULL, 'Canbus', NULL, 'No indicado', 'pza', 1, 11, 2, NULL),
    ('PEL-06', 'T10 Pellizco Estrobo 24 LED 2 pasos', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'PEL' AND s.nombre = 'T10 estrobo'), 'Foco LED de pellizco T10 estrobo con 24 LEDs y 2 pasos.', 'T10', 24, 'Estrobo, 2 pasos', NULL, 'No indicado', 'par', 2, 40, 2, NULL),
    ('PEL-07', 'T10 Pellizco Estrobo 8 LED 0158 (estrobo doble)', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'PEL' AND s.nombre = 'T10 estrobo'), 'Foco LED de pellizco T10 estrobo doble con 8 LEDs (ref. 0158); combinaciones de dos colores.', 'T10', 8, 'Estrobo doble', NULL, 'No indicado', 'par', 2, 40, 2, 'El catálogo dice "azuly rojo"; se interpretó como "Azul y rojo".'),
    ('PEL-08', 'T10 Pellizco 12 LED 0158 con control', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'PEL' AND s.nombre = 'T10 RGB con control'), 'Foco LED de pellizco T10 de 12 LEDs (ref. 0158), multicolor con control remoto.', 'T10', 12, 'RGB con control', NULL, 'No indicado', 'juego', 2, 80, 2, 'El catálogo escribe "RGV"; se asumió RGB. La foto muestra 2 focos y un control: confirmar contenido del juego.'),
    ('PEL-09', 'T10 Pellizco Canbus mediano 26 LED', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'PEL' AND s.nombre = 'T10 Canbus'), 'Foco LED de pellizco T10 Canbus mediano con 26 LEDs.', 'T10', 26, 'Canbus, mediano', NULL, 'No indicado', 'pza', 1, 30, 2, NULL),
    ('PEL-10', 'T10 Pellizco Canbus chico 6 LED', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'PEL' AND s.nombre = 'T10 Canbus'), 'Foco LED de pellizco T10 Canbus chico con 6 LEDs.', 'T10', 6, 'Canbus, chico', NULL, 'No indicado', 'pza', 1, 20, 3, NULL),
    ('PEL-11', 'T10 Mazorca 45 LED', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'PEL' AND s.nombre = 'T10 mazorca'), 'Foco LED T10 tipo mazorca con 45 LEDs.', 'T10', 45, 'Mazorca', NULL, 'No indicado', 'par', 2, 80, 4, NULL),
    ('BAS-01', '1141 Plano 9 LED', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'BAS' AND s.nombre = 'Plano (9 LED)'), 'Foco LED base 1141 plano de 9 LEDs, 1 polo, patas parejas.', '1141', 9, 'Plano, 1 polo, patas parejas', NULL, 'No indicado', 'par', 2, 35, 3, 'El catálogo dice "azul cristal" sin coma; se asumió Azul y Cristal.'),
    ('BAS-02', '1157 Plano 9 LED', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'BAS' AND s.nombre = 'Plano (9 LED)'), 'Foco LED base 1157 plano de 9 LEDs, 2 polos, patas dispares.', '1157', 9, 'Plano, 2 polos, patas dispares', NULL, 'No indicado', 'par', 2, 35, 3, NULL),
    ('BAS-03', '7507 Plano 9 LED', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'BAS' AND s.nombre = 'Plano (9 LED)'), 'Foco LED base 7507 plano de 9 LEDs, 1 polo, patas en V.', '7507', 9, 'Plano, 1 polo, patas en V', NULL, 'No indicado', 'par', 2, 35, 3, NULL),
    ('BAS-04', '7507 Mazorca 45 LED', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'BAS' AND s.nombre = 'Mazorca (45 LED)'), 'Foco LED base 7507 tipo mazorca de 45 LEDs, 1 polo, patas en V.', '7507', 45, 'Mazorca, 1 polo, patas en V', NULL, 'No indicado', 'par', 2, 80, 3, NULL),
    ('BAS-05', '7443 Mazorca 45 LED', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'BAS' AND s.nombre = 'Mazorca (45 LED)'), 'Foco LED base 7443 tipo mazorca de 45 LEDs.', '7443', 45, 'Mazorca', NULL, 'No indicado', 'par', 2, 80, 3, NULL),
    ('BAS-06', '1157 Mazorca 45 LED', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'BAS' AND s.nombre = 'Mazorca (45 LED)'), 'Foco LED base 1157 tipo mazorca de 45 LEDs, 2 polos, patas dispares.', '1157', 45, 'Mazorca, 2 polos, patas dispares', NULL, 'No indicado', 'par', 2, 80, 3, NULL),
    ('BAS-07', '3157 Mazorca 45 LED', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'BAS' AND s.nombre = 'Mazorca (45 LED)'), 'Foco LED base 3157 tipo mazorca de 45 LEDs.', '3157', 45, 'Mazorca', NULL, 'No indicado', 'par', 2, 80, 3, NULL),
    ('BAS-08', '1141 Mazorca 45 LED', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'BAS' AND s.nombre = 'Mazorca (45 LED)'), 'Foco LED base 1141 tipo mazorca de 45 LEDs.', '1141', 45, 'Mazorca', NULL, 'No indicado', 'par', 2, 80, 3, NULL),
    ('BAS-09', '7443 Estrobo', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'BAS' AND s.nombre = 'Estrobo'), 'Foco LED base 7443 estrobo.', '7443', NULL, 'Estrobo', NULL, 'No indicado', 'par', 2, 60, 4, NULL),
    ('BAS-10', '3157 Estrobo', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'BAS' AND s.nombre = 'Estrobo'), 'Foco LED base 3157 estrobo.', '3157', NULL, 'Estrobo', NULL, 'No indicado', 'par', 2, 60, 4, NULL),
    ('BAS-11', '1141 Estrobo', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'BAS' AND s.nombre = 'Estrobo'), 'Foco LED base 1141 estrobo, 1 polo, patas parejas.', '1141', NULL, 'Estrobo, 1 polo, patas parejas', NULL, 'No indicado', 'par', 2, 60, 4, NULL),
    ('BAS-12', '1157 Estrobo', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'BAS' AND s.nombre = 'Estrobo'), 'Foco LED base 1157 estrobo, 2 polos, patas dispares.', '1157', NULL, 'Estrobo, 2 polos, patas dispares', NULL, 'No indicado', 'pza', 1, 11, 4, 'PRECIO A VERIFICAR: el catálogo indica $11 por pieza; los demás estrobos cuestan $60 el par.'),
    ('BAS-13', '7507 Estrobo', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'BAS' AND s.nombre = 'Estrobo'), 'Foco LED base 7507 estrobo, 1 polo, patas en V.', '7507', NULL, 'Estrobo, 1 polo, patas en V', NULL, 'No indicado', 'par', 2, 60, 4, NULL),
    ('LIN-01', 'Luz interior 31 / 36 / 39 / 41 mm', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'LIN' AND s.nombre = 'Estándar'), 'Foco LED de luz interior (festón) en medidas de 31, 36, 39 y 41 mm.', 'Festón', NULL, 'Estándar', '31, 36, 39 y 41 mm', 'No indicado', 'pza', 1, 16, 4, NULL),
    ('LIN-02', 'Luz interior Canbus 31 / 36 / 39 / 41 mm', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'LIN' AND s.nombre = 'Canbus'), 'Foco LED de luz interior (festón) Canbus en medidas de 31, 36, 39 y 41 mm.', 'Festón', NULL, 'Canbus', '31, 36, 39 y 41 mm', 'No indicado', 'pza', 1, 33, 4, NULL),
    ('LIN-03', 'Luz interior bicolor 31 / 36 / 39 / 41 mm', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'LIN' AND s.nombre = 'Bicolor'), 'Foco LED de luz interior (festón) bicolor, de azul a blanca, en medidas de 31, 36, 39 y 41 mm.', 'Festón', NULL, 'Bicolor (azul a blanca)', '31, 36, 39 y 41 mm', 'No indicado', 'pza', 1, 23, 4, NULL),
    ('FAR-01', 'Faro LED H4 con lupa (moto)', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'FAR' AND s.nombre = 'Moto (H4 / H6)'), 'Foco LED para faro de moto H4 con lupa, luz alta y baja.', 'H4', NULL, 'Con lupa, alta y baja', NULL, 'No indicado', 'pza', 1, 130, 7, NULL),
    ('FAR-02', 'Faro LED H6 media vuelta pera con lupa bicolor (moto)', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'FAR' AND s.nombre = 'Moto (H4 / H6)'), 'Foco LED para faro de moto H6 media vuelta tipo pera con lupa, luz alta y baja.', 'H6', NULL, 'Media vuelta pera, con lupa, alta y baja', NULL, 'No indicado', 'pza', 1, 130, 7, NULL),
    ('FAR-03', 'Faro LED H4 bicolor y un color (moto)', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'FAR' AND s.nombre = 'Moto (H4 / H6)'), 'Foco LED para faro de moto H4, luz alta y baja; versión bicolor o de un solo color.', 'H4', NULL, 'Alta y baja', NULL, 'No indicado', 'pza', 1, 80, 7, NULL),
    ('FAR-04', 'Faro LED H6 media vuelta pera (moto)', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'FAR' AND s.nombre = 'Moto (H4 / H6)'), 'Foco LED para faro de moto H6 media vuelta tipo pera, luz alta y baja.', 'H6', NULL, 'Media vuelta pera, alta y baja', NULL, 'No indicado', 'pza', 1, 80, 7, NULL),
    ('FAR-05', 'Faro LED H4 3 caras', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'FAR' AND s.nombre = 'Auto (por par)'), 'Par de focos LED H4 de 3 caras, luz blanca.', 'H4', NULL, '3 caras', NULL, 'No indicado', 'par', 2, 280, 8, NULL),
    ('FAR-06', 'Faro LED H4 4 caras Hiperled', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'FAR' AND s.nombre = 'Auto (por par)'), 'Par de focos LED H4 de 4 caras Hiperled, luz blanca.', 'H4', NULL, '4 caras Hiperled', NULL, 'No indicado', 'par', 2, 290, 8, NULL),
    ('FAR-07', 'Faro LED 4 caras Hiperled (H1, H3, H7, H11, H13, 9004-9007)', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'FAR' AND s.nombre = 'Auto (por par)'), 'Par de focos LED de 4 caras Hiperled, luz blanca, disponible en varias bases.', 'H1 / H3 / H7 / H11 / H13 / 9004-9007', NULL, '4 caras Hiperled', NULL, 'No indicado', 'par', 2, 280, 8, 'El catálogo lista 9 bases con un solo precio; se separó en variantes por base.'),
    ('FAR-08', 'Faro LED H4 multicolor', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'FAR' AND s.nombre = 'Auto (por par)'), 'Par de focos LED H4 multicolor que cambian entre blanca, ámbar y cristal.', 'H4', NULL, 'Multicolor', NULL, 'No indicado', 'par', 2, 440, 8, NULL),
    ('AUX-01', 'Ojo de águila 23 mm', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'AUX' AND s.nombre = 'Ojo de águila'), 'Luces tipo ojo de águila de 23 mm, vendidas por par.', 'N/A', NULL, 'Ojo de águila', '23 mm', 'No indicado', 'par', 2, 70, 5, NULL),
    ('AUX-02', 'Barra LED 17 cm', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'AUX' AND s.nombre = 'Barra LED'), 'Barra LED de 17 cm.', 'N/A', NULL, 'Barra', '17 cm', 'No indicado', 'pza', 1, 30, 5, NULL),
    ('AUX-03', 'Módulo LED impermeable 3 LED 5054', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'AUX' AND s.nombre = 'Módulos LED'), 'Módulos LED impermeables de 3 LEDs (5054); tira de 20 piezas.', 'N/A', 3, 'Impermeable', NULL, 'No indicado', 'tira', 20, 150, 5, NULL),
    ('AUX-04', 'Módulo LED inyección impermeable 6 LED 12 V', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'AUX' AND s.nombre = 'Módulos LED'), 'Módulos LED de inyección impermeables de 6 LEDs a 12 V; tira de 20 piezas.', 'N/A', 6, 'Inyección, impermeable', NULL, '12 V', 'tira', 20, 230, 5, NULL),
    ('AUX-05', 'Módulo LED inyección impermeable 6 LED 24 V', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'AUX' AND s.nombre = 'Módulos LED'), 'Módulos LED de inyección impermeables de 6 LEDs a 24 V; tira de 20 piezas.', 'N/A', 6, 'Inyección, impermeable', NULL, '24 V', 'tira', 20, 230, 5, NULL),
    ('AUX-06', 'Módulo LED mini inyección impermeable 6 LED 12 V', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'AUX' AND s.nombre = 'Módulos LED'), 'Módulos LED mini de inyección impermeables de 6 LEDs a 12 V; tira de 20 piezas.', 'N/A', 6, 'Mini, inyección, impermeable', NULL, '12 V', 'tira', 20, 220, 5, NULL),
    ('AUX-07', 'Módulo LED chico impermeable 6 LED', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'AUX' AND s.nombre = 'Módulos LED'), 'Módulos LED chicos impermeables de 6 LEDs; tira de 20 piezas.', 'N/A', 6, 'Chico, impermeable', NULL, 'No indicado', 'tira', 20, 110, 6, NULL),
    ('AUX-08', 'Tira LED 5050 5 m 12 VCD', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'AUX' AND s.nombre = 'Tiras LED'), 'Tira LED 5050 de 5 metros a 12 VCD.', 'N/A', NULL, '5050', '5 m', '12 VCD', 'rollo', 1, 140, 7, NULL),
    ('AUX-09', 'Tira LED 5050 5 m 12 VCD (par, con opción RGB con control)', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'AUX' AND s.nombre = 'Tiras LED'), 'Tira LED 5050 de 5 metros a 12 VCD, vendida por par; incluye opción RGB con control.', 'N/A', NULL, '5050, RGB con control', '5 m', '12 VCD', 'par', 2, 240, 7, 'Mismo nombre que la tira de $140, pero se vende por "par"; confirmar contenido y precio.'),
    ('AUX-10', 'Faros auxiliares (por temporada)', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'AUX' AND s.nombre = 'Faros auxiliares'), 'Faros auxiliares de 12 V; los modelos cambian por temporada.', 'N/A', NULL, 'Por temporada', NULL, '12 V', 'par', 2, 390, 7, 'Los modelos cambian por temporada; registrar el modelo vigente en Variantes.'),
    ('USB-01', 'Cargador USB impermeable', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'USB' AND s.nombre = 'Impermeable'), 'Cargador USB impermeable de 12 V; salida de 1 y 2.1 A.', 'N/A', NULL, 'Impermeable', NULL, '12 V', 'pza', 1, 65, 5, 'El catálogo dice "1 entradas"; confirmar el número de puertos.'),
    ('USB-02', 'Cargador USB Touch con LED 2 entradas', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'USB' AND s.nombre = 'Con LED'), 'Cargador USB táctil (touch) con LED, 2 entradas, salida de 1 y 2.1 A.', 'N/A', NULL, 'Touch, con LED', NULL, '12 V a 24 V', 'pza', 1, 90, 5, NULL),
    ('USB-03', 'Cargador USB con LED 2 entradas', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'USB' AND s.nombre = 'Con LED'), 'Cargador USB con LED, 2 entradas, salida de 1 y 2.1 A.', 'N/A', NULL, 'Con LED', NULL, '12 V a 24 V', 'pza', 1, 90, 5, NULL),
    ('INT-01', 'Apagador cuadrado 2 posiciones', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'INT' AND s.nombre = 'Apagador cuadrado'), 'Apagador cuadrado de 2 posiciones, color negro.', 'N/A', NULL, '2 posiciones', '21 x 15 mm (por confirmar)', 'N/A', 'pza', 1, 10, 6, 'El catálogo indica "21x15cm"; se asumió mm.'),
    ('INT-02', 'Apagador cuadrado mini', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'INT' AND s.nombre = 'Apagador cuadrado'), 'Apagador cuadrado mini, color negro.', 'N/A', NULL, 'Mini', '10 x 15 mm (por confirmar)', 'N/A', 'pza', 1, 9, 6, 'El catálogo indica "10x15cm"; se asumió mm.'),
    ('INT-03', 'Interruptor momentáneo 3 posiciones', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'INT' AND s.nombre = 'Interruptor momentáneo'), 'Interruptor momentáneo de 3 posiciones, color negro.', 'N/A', NULL, 'Momentáneo, 3 posiciones', NULL, 'N/A', 'pza', 1, 35, 6, NULL),
    ('INT-04', 'Apagador cuadrado momentáneo', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'INT' AND s.nombre = 'Interruptor momentáneo'), 'Apagador cuadrado momentáneo, color negro.', 'N/A', NULL, 'Momentáneo', NULL, 'N/A', 'pza', 1, 18, 6, NULL),
    ('INT-05', 'Apagador redondo 23 mm', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'INT' AND s.nombre = 'Apagador redondo'), 'Apagador redondo de 23 mm de diámetro, color negro.', 'N/A', NULL, 'Estándar', '23 mm', 'N/A', 'pza', 1, 12, 6, NULL),
    ('INT-06', 'Apagador redondo mini 16 mm', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'INT' AND s.nombre = 'Apagador redondo'), 'Apagador redondo mini de 16 mm de diámetro, color negro.', 'N/A', NULL, 'Mini', '16 mm', 'N/A', 'pza', 1, 12, 6, NULL),
    ('INT-07', 'Apagador redondo con luz 23 mm', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'INT' AND s.nombre = 'Apagador redondo'), 'Apagador redondo con luz LED azul, 23 mm de diámetro, color negro.', 'N/A', NULL, 'Con luz LED azul', '23 mm', 'N/A', 'pza', 1, 17, 6, NULL),
    ('INT-08', 'Botón push metálico 7 mm NA', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'INT' AND s.nombre = 'Botón push'), 'Botón push metálico de 7 mm de diámetro, normalmente abierto (NA), color negro.', 'N/A', NULL, 'Push, NA', '7 mm', 'N/A', 'pza', 1, 10, 6, '"NA" interpretado como normalmente abierto.'),
    ('INT-09', 'Botón push plástico momentáneo impermeable 12 mm', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'INT' AND s.nombre = 'Botón push'), 'Botón push plástico momentáneo impermeable de 12 mm de diámetro, color azul.', 'N/A', NULL, 'Momentáneo, impermeable', '12 mm', 'N/A', 'pza', 1, 17, 7, NULL),
    ('INT-10', 'Botón push plástico fijo 12 mm', (SELECT s.id FROM subcategorias s JOIN categorias c ON c.id = s.categoria_id WHERE c.prefijo = 'INT' AND s.nombre = 'Botón push'), 'Botón push plástico fijo de 12 mm de diámetro, color negro.', 'N/A', NULL, 'Fijo', '12 mm', 'N/A', 'pza', 1, 12, 7, NULL);

INSERT INTO variantes (codigo, item, variante, codigo_barras, codigo_barras_proveedor, existencias) VALUES
    ('PEL-01-01', 'PEL-01', 'Azul', '2000000000015', NULL, NULL),
    ('PEL-01-02', 'PEL-01', 'Cristal', '2000000000022', NULL, NULL),
    ('PEL-01-03', 'PEL-01', 'Blanco', '2000000000039', NULL, NULL),
    ('PEL-01-04', 'PEL-01', 'Verde', '2000000000046', NULL, NULL),
    ('PEL-01-05', 'PEL-01', 'Amarillo', '2000000000053', NULL, NULL),
    ('PEL-01-06', 'PEL-01', 'Rojo', '2000000000060', NULL, NULL),
    ('PEL-01-07', 'PEL-01', 'Rosa', '2000000000077', NULL, NULL),
    ('PEL-02-01', 'PEL-02', 'Azul', '2000000000084', NULL, NULL),
    ('PEL-02-02', 'PEL-02', 'Cristal', '2000000000091', NULL, NULL),
    ('PEL-02-03', 'PEL-02', 'Blanco', '2000000000107', NULL, NULL),
    ('PEL-02-04', 'PEL-02', 'Verde', '2000000000114', NULL, NULL),
    ('PEL-02-05', 'PEL-02', 'Amarillo', '2000000000121', NULL, NULL),
    ('PEL-02-06', 'PEL-02', 'Rojo', '2000000000138', NULL, NULL),
    ('PEL-02-07', 'PEL-02', 'Rosa', '2000000000145', NULL, NULL),
    ('PEL-03-01', 'PEL-03', 'Azul', '2000000000152', NULL, NULL),
    ('PEL-03-02', 'PEL-03', 'Blanco', '2000000000169', NULL, NULL),
    ('PEL-03-03', 'PEL-03', 'Verde', '2000000000176', NULL, NULL),
    ('PEL-03-04', 'PEL-03', 'Amarillo', '2000000000183', NULL, NULL),
    ('PEL-03-05', 'PEL-03', 'Rojo', '2000000000190', NULL, NULL),
    ('PEL-03-06', 'PEL-03', 'Rosa', '2000000000206', NULL, NULL),
    ('PEL-04-01', 'PEL-04', 'Blanco', '2000000000213', NULL, NULL),
    ('PEL-04-02', 'PEL-04', 'Azul', '2000000000220', NULL, NULL),
    ('PEL-04-03', 'PEL-04', 'Amarillo', '2000000000237', NULL, NULL),
    ('PEL-04-04', 'PEL-04', 'Verde', '2000000000244', NULL, NULL),
    ('PEL-04-05', 'PEL-04', 'Rojo', '2000000000251', NULL, NULL),
    ('PEL-05-01', 'PEL-05', 'Cristal', '2000000000268', NULL, NULL),
    ('PEL-05-02', 'PEL-05', 'Azul', '2000000000275', NULL, NULL),
    ('PEL-05-03', 'PEL-05', 'Blanco', '2000000000282', NULL, NULL),
    ('PEL-05-04', 'PEL-05', 'Rosa', '2000000000299', NULL, NULL),
    ('PEL-06-01', 'PEL-06', 'Cristal', '2000000000305', NULL, NULL),
    ('PEL-06-02', 'PEL-06', 'Blanco', '2000000000312', NULL, NULL),
    ('PEL-06-03', 'PEL-06', 'Ámbar', '2000000000329', NULL, NULL),
    ('PEL-06-04', 'PEL-06', 'Rojo', '2000000000336', NULL, NULL),
    ('PEL-07-01', 'PEL-07', 'Blanco y amarillo', '2000000000343', NULL, NULL),
    ('PEL-07-02', 'PEL-07', 'Blanco y azul', '2000000000350', NULL, NULL),
    ('PEL-07-03', 'PEL-07', 'Azul y rojo', '2000000000367', NULL, NULL),
    ('PEL-07-04', 'PEL-07', 'Azul y amarillo', '2000000000374', NULL, NULL),
    ('PEL-08-01', 'PEL-08', 'RGB con control', '2000000000381', NULL, NULL),
    ('PEL-09-01', 'PEL-09', 'Blanco', '2000000000398', NULL, NULL),
    ('PEL-09-02', 'PEL-09', 'Azul', '2000000000404', NULL, NULL),
    ('PEL-09-03', 'PEL-09', 'Cristal', '2000000000411', NULL, NULL),
    ('PEL-09-04', 'PEL-09', 'Ámbar', '2000000000428', NULL, NULL),
    ('PEL-09-05', 'PEL-09', 'Rojo', '2000000000435', NULL, NULL),
    ('PEL-10-01', 'PEL-10', 'Azul', '2000000000442', NULL, NULL),
    ('PEL-10-02', 'PEL-10', 'Cristal', '2000000000459', NULL, NULL),
    ('PEL-10-03', 'PEL-10', 'Blanco', '2000000000466', NULL, NULL),
    ('PEL-10-04', 'PEL-10', 'Ámbar', '2000000000473', NULL, NULL),
    ('PEL-10-05', 'PEL-10', 'Rojo', '2000000000480', NULL, NULL),
    ('PEL-11-01', 'PEL-11', 'Blanco', '2000000000497', NULL, NULL),
    ('BAS-01-01', 'BAS-01', 'Blanco', '2000000000503', NULL, NULL),
    ('BAS-01-02', 'BAS-01', 'Ámbar', '2000000000510', NULL, NULL),
    ('BAS-01-03', 'BAS-01', 'Rojo', '2000000000527', NULL, NULL),
    ('BAS-01-04', 'BAS-01', 'Azul', '2000000000534', NULL, NULL),
    ('BAS-01-05', 'BAS-01', 'Cristal', '2000000000541', NULL, NULL),
    ('BAS-02-01', 'BAS-02', 'Blanco', '2000000000558', NULL, NULL),
    ('BAS-02-02', 'BAS-02', 'Ámbar', '2000000000565', NULL, NULL),
    ('BAS-02-03', 'BAS-02', 'Rojo', '2000000000572', NULL, NULL),
    ('BAS-03-01', 'BAS-03', 'Blanco', '2000000000589', NULL, NULL),
    ('BAS-03-02', 'BAS-03', 'Ámbar', '2000000000596', NULL, NULL),
    ('BAS-04-01', 'BAS-04', 'Blanco', '2000000000602', NULL, NULL),
    ('BAS-04-02', 'BAS-04', 'Ámbar', '2000000000619', NULL, NULL),
    ('BAS-04-03', 'BAS-04', 'Cristal', '2000000000626', NULL, NULL),
    ('BAS-05-01', 'BAS-05', 'Blanco', '2000000000633', NULL, NULL),
    ('BAS-05-02', 'BAS-05', 'Ámbar', '2000000000640', NULL, NULL),
    ('BAS-06-01', 'BAS-06', 'Blanco', '2000000000657', NULL, NULL),
    ('BAS-06-02', 'BAS-06', 'Ámbar', '2000000000664', NULL, NULL),
    ('BAS-06-03', 'BAS-06', 'Rojo', '2000000000671', NULL, NULL),
    ('BAS-07-01', 'BAS-07', 'Blanco', '2000000000688', NULL, NULL),
    ('BAS-07-02', 'BAS-07', 'Ámbar', '2000000000695', NULL, NULL),
    ('BAS-08-01', 'BAS-08', 'Blanco', '2000000000701', NULL, NULL),
    ('BAS-08-02', 'BAS-08', 'Ámbar', '2000000000718', NULL, NULL),
    ('BAS-08-03', 'BAS-08', 'Cristal', '2000000000725', NULL, NULL),
    ('BAS-09-01', 'BAS-09', 'Blanco', '2000000000732', NULL, NULL),
    ('BAS-09-02', 'BAS-09', 'Rojo', '2000000000749', NULL, NULL),
    ('BAS-10-01', 'BAS-10', 'Blanco', '2000000000756', NULL, NULL),
    ('BAS-10-02', 'BAS-10', 'Rojo', '2000000000763', NULL, NULL),
    ('BAS-11-01', 'BAS-11', 'Rojo', '2000000000770', NULL, NULL),
    ('BAS-11-02', 'BAS-11', 'Azul', '2000000000787', NULL, NULL),
    ('BAS-11-03', 'BAS-11', 'Blanco', '2000000000794', NULL, NULL),
    ('BAS-11-04', 'BAS-11', 'Amarillo', '2000000000800', NULL, NULL),
    ('BAS-12-01', 'BAS-12', 'Rojo', '2000000000817', NULL, NULL),
    ('BAS-12-02', 'BAS-12', 'Azul', '2000000000824', NULL, NULL),
    ('BAS-12-03', 'BAS-12', 'Blanco', '2000000000831', NULL, NULL),
    ('BAS-12-04', 'BAS-12', 'Amarillo', '2000000000848', NULL, NULL),
    ('BAS-13-01', 'BAS-13', 'Blanco', '2000000000855', NULL, NULL),
    ('BAS-13-02', 'BAS-13', 'Amarillo', '2000000000862', NULL, NULL),
    ('LIN-01-01', 'LIN-01', 'Blanco 31 mm', '2000000000879', NULL, NULL),
    ('LIN-01-02', 'LIN-01', 'Blanco 36 mm', '2000000000886', NULL, NULL),
    ('LIN-01-03', 'LIN-01', 'Blanco 39 mm', '2000000000893', NULL, NULL),
    ('LIN-01-04', 'LIN-01', 'Blanco 41 mm', '2000000000909', NULL, NULL),
    ('LIN-02-01', 'LIN-02', 'Blanco 31 mm', '2000000000916', NULL, NULL),
    ('LIN-02-02', 'LIN-02', 'Blanco 36 mm', '2000000000923', NULL, NULL),
    ('LIN-02-03', 'LIN-02', 'Blanco 39 mm', '2000000000930', NULL, NULL),
    ('LIN-02-04', 'LIN-02', 'Blanco 41 mm', '2000000000947', NULL, NULL),
    ('LIN-03-01', 'LIN-03', 'Azul a blanca 31 mm', '2000000000954', NULL, NULL),
    ('LIN-03-02', 'LIN-03', 'Azul a blanca 36 mm', '2000000000961', NULL, NULL),
    ('LIN-03-03', 'LIN-03', 'Azul a blanca 39 mm', '2000000000978', NULL, NULL),
    ('LIN-03-04', 'LIN-03', 'Azul a blanca 41 mm', '2000000000985', NULL, NULL),
    ('FAR-01-01', 'FAR-01', 'Bicolor blanca y amarilla', '2000000000992', NULL, NULL),
    ('FAR-01-02', 'FAR-01', 'Blanca', '2000000001005', NULL, NULL),
    ('FAR-02-01', 'FAR-02', 'Bicolor blanca y amarilla', '2000000001012', NULL, NULL),
    ('FAR-02-02', 'FAR-02', 'Blanca', '2000000001029', NULL, NULL),
    ('FAR-03-01', 'FAR-03', 'Bicolor blanca y amarilla', '2000000001036', NULL, NULL),
    ('FAR-03-02', 'FAR-03', 'Blanca', '2000000001043', NULL, NULL),
    ('FAR-04-01', 'FAR-04', 'Bicolor blanca y amarilla', '2000000001050', NULL, NULL),
    ('FAR-04-02', 'FAR-04', 'Blanca', '2000000001067', NULL, NULL),
    ('FAR-05-01', 'FAR-05', 'Blanca', '2000000001074', NULL, NULL),
    ('FAR-06-01', 'FAR-06', 'Blanca', '2000000001081', NULL, NULL),
    ('FAR-07-01', 'FAR-07', 'H1', '2000000001098', NULL, NULL),
    ('FAR-07-02', 'FAR-07', 'H3', '2000000001104', NULL, NULL),
    ('FAR-07-03', 'FAR-07', 'H7', '2000000001111', NULL, NULL),
    ('FAR-07-04', 'FAR-07', 'H11', '2000000001128', NULL, NULL),
    ('FAR-07-05', 'FAR-07', 'H13', '2000000001135', NULL, NULL),
    ('FAR-07-06', 'FAR-07', '9004', '2000000001142', NULL, NULL),
    ('FAR-07-07', 'FAR-07', '9005', '2000000001159', NULL, NULL),
    ('FAR-07-08', 'FAR-07', '9006', '2000000001166', NULL, NULL),
    ('FAR-07-09', 'FAR-07', '9007', '2000000001173', NULL, NULL),
    ('FAR-08-01', 'FAR-08', 'Multicolor (blanca / ámbar / cristal)', '2000000001180', NULL, NULL),
    ('AUX-01-01', 'AUX-01', 'Azul', '2000000001197', NULL, NULL),
    ('AUX-01-02', 'AUX-01', 'Cristal', '2000000001203', NULL, NULL),
    ('AUX-01-03', 'AUX-01', 'Blanco', '2000000001210', NULL, NULL),
    ('AUX-01-04', 'AUX-01', 'Ámbar', '2000000001227', NULL, NULL),
    ('AUX-01-05', 'AUX-01', 'Rojo', '2000000001234', NULL, NULL),
    ('AUX-01-06', 'AUX-01', 'Verde', '2000000001241', NULL, NULL),
    ('AUX-02-01', 'AUX-02', 'Azul', '2000000001258', NULL, NULL),
    ('AUX-02-02', 'AUX-02', 'Cristal', '2000000001265', NULL, NULL),
    ('AUX-02-03', 'AUX-02', 'Blanco', '2000000001272', NULL, NULL),
    ('AUX-02-04', 'AUX-02', 'Rosa', '2000000001289', NULL, NULL),
    ('AUX-02-05', 'AUX-02', 'Ámbar', '2000000001296', NULL, NULL),
    ('AUX-03-01', 'AUX-03', 'Blanco', '2000000001302', NULL, NULL),
    ('AUX-03-02', 'AUX-03', 'Azul', '2000000001319', NULL, NULL),
    ('AUX-03-03', 'AUX-03', 'Verde', '2000000001326', NULL, NULL),
    ('AUX-03-04', 'AUX-03', 'Amarillo', '2000000001333', NULL, NULL),
    ('AUX-03-05', 'AUX-03', 'Rojo', '2000000001340', NULL, NULL),
    ('AUX-04-01', 'AUX-04', 'Blanco', '2000000001357', NULL, NULL),
    ('AUX-04-02', 'AUX-04', 'Azul', '2000000001364', NULL, NULL),
    ('AUX-04-03', 'AUX-04', 'Verde', '2000000001371', NULL, NULL),
    ('AUX-04-04', 'AUX-04', 'Amarillo', '2000000001388', NULL, NULL),
    ('AUX-04-05', 'AUX-04', 'Rojo', '2000000001395', NULL, NULL),
    ('AUX-04-06', 'AUX-04', 'Rosa', '2000000001401', NULL, NULL),
    ('AUX-05-01', 'AUX-05', 'Blanco', '2000000001418', NULL, NULL),
    ('AUX-05-02', 'AUX-05', 'Azul', '2000000001425', NULL, NULL),
    ('AUX-05-03', 'AUX-05', 'Verde', '2000000001432', NULL, NULL),
    ('AUX-05-04', 'AUX-05', 'Amarillo', '2000000001449', NULL, NULL),
    ('AUX-06-01', 'AUX-06', 'Blanco', '2000000001456', NULL, NULL),
    ('AUX-06-02', 'AUX-06', 'Azul', '2000000001463', NULL, NULL),
    ('AUX-06-03', 'AUX-06', 'Verde', '2000000001470', NULL, NULL),
    ('AUX-06-04', 'AUX-06', 'Rojo', '2000000001487', NULL, NULL),
    ('AUX-07-01', 'AUX-07', 'Blanco', '2000000001494', NULL, NULL),
    ('AUX-08-01', 'AUX-08', 'Blanco', '2000000001500', NULL, NULL),
    ('AUX-08-02', 'AUX-08', 'Azul', '2000000001517', NULL, NULL),
    ('AUX-08-03', 'AUX-08', 'Rojo', '2000000001524', NULL, NULL),
    ('AUX-08-04', 'AUX-08', 'Verde', '2000000001531', NULL, NULL),
    ('AUX-09-01', 'AUX-09', 'Blanco', '2000000001548', NULL, NULL),
    ('AUX-09-02', 'AUX-09', 'Azul', '2000000001555', NULL, NULL),
    ('AUX-09-03', 'AUX-09', 'Rojo', '2000000001562', NULL, NULL),
    ('AUX-09-04', 'AUX-09', 'Verde', '2000000001579', NULL, NULL),
    ('AUX-09-05', 'AUX-09', 'RGB con control', '2000000001586', NULL, NULL),
    ('AUX-10-01', 'AUX-10', 'Modelo vigente (por registrar)', '2000000001593', NULL, NULL),
    ('USB-01-01', 'USB-01', 'Único', '2000000001609', NULL, NULL),
    ('USB-02-01', 'USB-02', 'Único', '2000000001616', NULL, NULL),
    ('USB-03-01', 'USB-03', 'Único', '2000000001623', NULL, NULL),
    ('INT-01-01', 'INT-01', 'Negro', '2000000001630', NULL, NULL),
    ('INT-02-01', 'INT-02', 'Negro', '2000000001647', NULL, NULL),
    ('INT-03-01', 'INT-03', 'Negro', '2000000001654', NULL, NULL),
    ('INT-04-01', 'INT-04', 'Negro', '2000000001661', NULL, NULL),
    ('INT-05-01', 'INT-05', 'Negro', '2000000001678', NULL, NULL),
    ('INT-06-01', 'INT-06', 'Negro', '2000000001685', NULL, NULL),
    ('INT-07-01', 'INT-07', 'Negro, LED azul', '2000000001692', NULL, NULL),
    ('INT-08-01', 'INT-08', 'Negro', '2000000001708', NULL, NULL),
    ('INT-09-01', 'INT-09', 'Azul', '2000000001715', NULL, NULL),
    ('INT-10-01', 'INT-10', 'Negro', '2000000001722', NULL, NULL);

-- El siguiente código automático continúa después del último asignado.
SELECT setval('seq_ean_interno', (SELECT max(substr(codigo_barras, 3, 10)::bigint) FROM variantes));

COMMIT;

-- ---------------------------------------------------------------- consultas de ejemplo
-- Inventario completo con estado:
--   SELECT item, nombre, categoria, existencias, stock_minimo, estado FROM v_inventario ORDER BY item;
-- Modelos por reordenar:
--   SELECT item, nombre, existencias, stock_minimo FROM v_inventario WHERE estado = 'Reordenar';
-- Registrar un conteo (piezas sueltas):
--   UPDATE variantes SET existencias = 24 WHERE codigo = 'PEL-01-01';
-- Capturar costo y mayoreo de un modelo:
--   UPDATE productos SET costo = 6, precio_mayoreo = 9 WHERE item = 'PEL-01';
-- Buscar una variante por su código de barras (lo que lee el escáner):
--   SELECT codigo, producto, variante, existencias FROM v_variantes WHERE codigo_barras = '2000000000015';
-- Variante nueva (el código de barras se asigna solo):
--   INSERT INTO variantes (codigo, item, variante) VALUES ('PEL-01-08', 'PEL-01', 'Naranja') RETURNING codigo_barras;
-- Buscar por texto:
--   SELECT item, nombre, precio_venta FROM productos WHERE nombre ILIKE '%canbus%';
-- Resumen por categoría:
--   SELECT * FROM v_resumen_categorias;
