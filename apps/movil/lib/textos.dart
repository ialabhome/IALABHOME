// Los estados en castellano y el icono de cada aparato (lo mismo que dice la página de IALABHOME).
import 'package:flutter/material.dart';
import 'idioma.dart';

final tEstado = {
  'on': tr('Encendido'), 'off': tr('Apagado'), 'unavailable': tr('No disponible'), 'unknown': tr('Desconocido'),
  'open': tr('Abierta'), 'closed': tr('Cerrada'), 'opening': tr('Abriendo'), 'closing': tr('Cerrando'), 'stopped': tr('Parada'),
  'playing': tr('Sonando'), 'paused': tr('En pausa'), 'idle': tr('En reposo'), 'standby': tr('En espera'),
  'heat': tr('Calor'), 'cool': tr('Frío'), 'dry': tr('Seco'), 'fan_only': tr('Ventilador'), 'heat_cool': tr('Auto'), 'auto': tr('Auto'),
  'locked': tr('Cerrada'), 'unlocked': tr('Abierta'), 'home': tr('En casa'), 'not_home': tr('Fuera'),
  'armed_away': tr('Armada (fuera)'), 'armed_home': tr('Armada (en casa)'), 'disarmed': tr('Desarmada'), 'triggered': tr('¡Disparada!'),
  'high': tr('Alto'), 'med': tr('Medio'), 'medium': tr('Medio'), 'low': tr('Bajo'), 'quiet': tr('Silencio'),
};

final tBinario = {
  'occupancy': ['Hay alguien', tr('Nadie')], 'motion': ['Movimiento', tr('Quieto')], 'presence': ['Hay alguien', tr('Nadie')],
  'door': ['Abierta', tr('Cerrada')], 'window': ['Abierta', tr('Cerrada')], 'opening': ['Abierta', tr('Cerrada')],
  'garage_door': ['Abierta', tr('Cerrada')], 'moisture': ['¡FUGA!', tr('Seco')], 'smoke': ['¡HUMO!', tr('Bien')],
  'gas': ['¡GAS!', tr('Bien')], 'battery': ['Batería baja', tr('Bien')], 'connectivity': ['Conectado', tr('Desconectado')],
  'problem': ['Problema', tr('Bien')], 'tamper': ['¡Manipulado!', tr('Bien')], 'vibration': ['Vibra', tr('Quieto')],
  'light': ['Luz', tr('Oscuro')], 'plug': ['Enchufado', tr('Desenchufado')], 'power': ['Con corriente', tr('Sin corriente')],
};

final tTiempo = {
  'sunny': tr('Soleado'), 'clear-night': tr('Despejado'), 'cloudy': tr('Nublado'), 'partlycloudy': tr('Algo nublado'),
  'rainy': tr('Lluvia'), 'pouring': tr('Lluvia fuerte'), 'fog': tr('Niebla'), 'windy': tr('Viento'), 'windy-variant': tr('Viento y nubes'),
  'snowy': tr('Nieve'), 'snowy-rainy': tr('Aguanieve'), 'lightning': tr('Tormenta'), 'lightning-rainy': tr('Tormenta y lluvia'),
  'hail': tr('Granizo'), 'exceptional': tr('Raro'),
};

const iTiempo = {
  'sunny': Icons.wb_sunny_rounded, 'clear-night': Icons.nightlight_round, 'cloudy': Icons.cloud_rounded,
  'partlycloudy': Icons.wb_cloudy_rounded, 'rainy': Icons.grain_rounded, 'pouring': Icons.thunderstorm_rounded,
  'fog': Icons.foggy, 'windy': Icons.air_rounded, 'windy-variant': Icons.air_rounded, 'snowy': Icons.ac_unit_rounded,
  'snowy-rainy': Icons.ac_unit_rounded, 'lightning': Icons.flash_on_rounded, 'lightning-rainy': Icons.thunderstorm_rounded,
  'hail': Icons.grain_rounded,
};

String dominio(String id) => id.split('.').first;

const conmutables = {'switch', 'light', 'fan', 'input_boolean', 'automation', 'siren'};
const encendidos = {'on', 'open', 'playing', 'heat', 'cool', 'dry', 'fan_only', 'heat_cool', 'auto', 'home', 'unlocked'};

Map<String, dynamic> attrsDe(Map<String, dynamic>? e) =>
    e == null ? const {} : Map<String, dynamic>.from((e['attrs'] ?? e['attributes'] ?? const {}) as Map);

String numero(num n) {
  final v = n.abs() >= 100 ? n.round().toString() : ((n * 10).round() / 10).toString();
  return (v.endsWith('.0') ? v.substring(0, v.length - 2) : v).replaceAll('.', ',');
}

String textoEstado(String id, Map<String, dynamic>? e) {
  if (e == null) return tr('No existe');
  final s = '${e['estado']}';
  final d = dominio(id);
  final a = attrsDe(e);
  if (s == 'unavailable' || s == 'unknown') return tEstado[s]!;
  if (d == 'binary_sensor') {
    final par = tBinario[a['device_class']];
    return par != null ? (s == 'on' ? par[0] : par[1]) : (tEstado[s] ?? s);
  }
  if (d == 'weather') return tTiempo[s] ?? s;
  if (d == 'automation') return s == 'on' ? 'Activa' : tr('Parada');
  if (d == 'script') return s == 'on' ? 'En marcha' : tr('Lista');
  if (d == 'sensor' || d == 'number' || d == 'input_number') {
    final n = num.tryParse(s);
    final u = a['unit_of_measurement'];
    return '${n == null ? s : numero(n)}${u != null ? ' $u' : ''}';
  }
  if (d == 'cover' && a['current_position'] != null && s != 'closed') {
    return '${tEstado[s] ?? s} · ${a['current_position']}%';
  }
  if (d == 'climate') {
    final ahora = a['current_temperature'];
    return '${tEstado[s] ?? s}${a['temperature'] != null && s != 'off' ? ' a ${a['temperature']}°' : ''}'
        '${ahora != null ? ' · ahora $ahora°' : ''}';
  }
  return tEstado[s] ?? s;
}

IconData iconoDe(String id, Map<String, dynamic>? e) {
  final d = dominio(id);
  final a = attrsDe(e);
  final s = '${e?['estado']}';
  final dc = '${a['device_class'] ?? ''}';
  final on = s == 'on';
  switch (d) {
    case 'light':
      return on ? Icons.lightbulb_rounded : Icons.lightbulb_outline_rounded;
    case 'switch':
    case 'input_boolean':
      return on ? Icons.toggle_on_rounded : Icons.toggle_off_outlined;
    case 'fan':
      return Icons.mode_fan_off_rounded;
    case 'cover':
      return s == 'closed' ? Icons.blinds_closed_rounded : Icons.blinds_rounded;
    case 'climate':
      return Icons.ac_unit_rounded;
    case 'camera':
      return Icons.videocam_rounded;
    case 'media_player':
      return Icons.speaker_rounded;
    case 'automation':
      return Icons.smart_toy_outlined;
    case 'script':
    case 'scene':
      return Icons.play_circle_outline_rounded;
    case 'button':
    case 'input_button':
      return Icons.touch_app_rounded;
    case 'lock':
      return s == 'locked' ? Icons.lock_rounded : Icons.lock_open_rounded;
    case 'weather':
      return iTiempo[s] ?? Icons.wb_cloudy_rounded;
    case 'person':
    case 'device_tracker':
      return s == 'home' ? Icons.home_rounded : Icons.directions_walk_rounded;
    case 'number':
    case 'input_number':
      return Icons.tune_rounded;
    case 'select':
    case 'input_select':
      return Icons.list_rounded;
    case 'binary_sensor':
      return switch (dc) {
        'occupancy' || 'motion' || 'presence' => on ? Icons.directions_run_rounded : Icons.accessibility_new_rounded,
        'door' || 'opening' || 'garage_door' => on ? Icons.door_front_door_outlined : Icons.door_front_door_rounded,
        'window' => on ? Icons.window_outlined : Icons.window_rounded,
        'moisture' => Icons.water_drop_rounded,
        'smoke' || 'gas' => Icons.local_fire_department_rounded,
        'vibration' => Icons.vibration_rounded,
        'battery' => Icons.battery_alert_rounded,
        _ => on ? Icons.radio_button_checked_rounded : Icons.radio_button_unchecked_rounded,
      };
    case 'sensor':
      if (dc == 'battery') return Icons.battery_std_rounded;
      return switch (dc) {
        'temperature' => Icons.thermostat_rounded,
        'humidity' => Icons.water_drop_outlined,
        'power' => Icons.bolt_rounded,
        'energy' => Icons.electric_meter_rounded,
        'voltage' || 'current' || 'frequency' => Icons.electrical_services_rounded,
        'illuminance' => Icons.light_mode_rounded,
        'pressure' || 'atmospheric_pressure' => Icons.speed_rounded,
        'wind_speed' => Icons.air_rounded,
        'precipitation' || 'precipitation_intensity' => Icons.grain_rounded,
        'irradiance' => Icons.solar_power_rounded,
        'signal_strength' => Icons.wifi_rounded,
        _ => Icons.show_chart_rounded,
      };
  }
  return Icons.circle_outlined;
}
