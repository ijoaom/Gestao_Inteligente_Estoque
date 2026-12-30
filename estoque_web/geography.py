"""Mapa offline demonstrativo do Triângulo Mineiro, com coordenadas aproximadas."""
import math
import re

# Coordenadas públicas aproximadas dos centros urbanos. Não representam endereços
# de lojas reais; as unidades e seus nomes são inteiramente fictícios.
CITIES = {
    'Uberlândia': (-48.2772, -18.9186),
    'Uberaba': (-47.9381, -19.7470),
    'Araguari': (-48.1872, -18.6470),
    'Ituiutaba': (-49.4630, -18.9740),
    'Patos de Minas': (-46.5180, -18.5780),
    'Patrocínio': (-46.9930, -18.9430),
    'Araxá': (-46.9400, -19.5900),
    'Frutal': (-48.9400, -20.0250),
}

# Silhuetas ilustrativas da região, usadas apenas como contexto visual offline.
# Os pontos das unidades, diferentemente das silhuetas, são projetados por cidade.
REGION_SHAPES = [
    [(65,105),(120,65),(205,72),(260,48),(340,65),(420,50),(490,92),
     (505,175),(475,220),(492,290),(455,355),(390,390),(325,375),
     (270,420),(190,398),(135,420),(80,360),(48,285),(62,205)],
]


def _city_from_store(name):
    # Formato esperado: "101 · Uberlândia Centro".
    text = str(name).split('·', 1)[-1].strip()
    for city in CITIES:
        if text == city or text.startswith(city + ' '):
            return city
    return None


def _project(city):
    lon, lat = CITIES[city]
    lon_min, lon_max = -49.75, -46.20
    lat_min, lat_max = -20.20, -18.35
    x = 55 + (lon - lon_min) / (lon_max - lon_min) * 445
    y = 55 + (lat_max - lat) / (lat_max - lat_min) * 350
    return round(x, 2), round(y, 2)


def _path(points):
    return 'M' + ' L'.join(f'{x},{y}' for x, y in points) + ' Z'


CITY_LABEL_OFFSETS = {
    # Deslocamentos em pixels no mapa para manter os nomes legíveis.
    'Uberlândia': (0, 55, 'middle'),
    'Uberaba': (30, 23, 'start'),
    'Araguari': (28, -15, 'start'),
    'Ituiutaba': (30, 5, 'start'),
    'Patos de Minas': (-12, -31, 'end'),
    'Patrocínio': (29, -12, 'start'),
    'Araxá': (30, 22, 'start'),
    'Frutal': (30, 25, 'start'),
}


def map_data(stores):
    """Projeta unidades em coordenadas reais aproximadas do Triângulo Mineiro."""
    ordered = sorted(stores, key=lambda row: -row['cost_excess'])
    maximum = max([row['cost_excess'] for row in ordered] or [0])
    points, unmapped = [], []
    city_counts = {}
    city_totals = {}
    for row in ordered:
        detected = _city_from_store(row['name'])
        if detected:
            city_totals[detected] = city_totals.get(detected, 0) + 1
    for rank, row in enumerate(ordered, 1):
        city = _city_from_store(row['name'])
        if not city:
            unmapped.append(row['name'])
            continue
        anchor_x, anchor_y = _project(city)
        same_city_index = city_counts.get(city, 0)
        city_counts[city] = same_city_index + 1
        offsets = [(-12, -10), (12, 10), (0, 0), (-16, 13)]
        dx, dy = offsets[same_city_index % len(offsets)] if city_totals.get(city, 0) > 1 else (0, 0)
        x, y = round(anchor_x + dx, 2), round(anchor_y + dy, 2)
        code_match = re.match(r'\s*(\d+)', str(row['name']))
        code = code_match.group(1)[-3:] if code_match else str(rank).zfill(3)
        radius = round(8 + 15 * math.sqrt(row['cost_excess'] / maximum), 2) if maximum and row['cost_excess'] > 0 else 6
        points.append({**row, 'code': code, 'city': city, 'x': x, 'y': y,
                       'anchor_x': anchor_x, 'anchor_y': anchor_y, 'rank': rank, 'radius': radius})
    paths = [_path(shape) for shape in REGION_SHAPES]
    city_labels = []
    for city in sorted(city_counts, key=lambda value: _project(value)[0]):
        anchor_x, anchor_y = _project(city)
        dx, dy, text_anchor = CITY_LABEL_OFFSETS.get(city, (14, -12, 'start'))
        city_labels.append({'city': city, 'x': round(anchor_x + dx, 2),
                            'y': round(anchor_y + dy, 2), 'anchor': text_anchor})
    note = ('Nomes identificam municípios; códigos nos círculos identificam unidades e o tamanho representa o custo excedente. '
            'Coordenadas municipais aproximadas; unidades e dados fictícios, sem endereços reais.')
    return {'paths': paths, 'points': points, 'city_labels': city_labels, 'unmapped': unmapped,
            'source': 'coordenadas municipais aproximadas', 'note': note}
