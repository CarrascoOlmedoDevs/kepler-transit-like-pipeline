"""Umbra v2-C (experimental) · aplica el cambio de búsqueda a una COPIA del código, nunca al que usa la red.

    python analisis/v2c_parche.py <copia>/kepler_detector/scanner.py

Dos cambios en el bucle de búsqueda de varias señales por estrella (scanner.scan):
  1. Si el pico más fuerte de BLS no llega al umbral (SNR 7,1 / 2 tránsitos), la v1 daba la estrella por
     terminada aunque el segundo o tercer pico fuera un planeta claro. La v2-C prueba hasta 10 picos.
  2. Un periodo ya encontrado (±2 %; su doble, triple, mitad o tercio ±0,5 %) no vuelve a ocupar un hueco: la
     variabilidad de la estrella es sinusoidal, la máscara de tránsito no la borra y la v1 la volvía a
     encontrar en cada vuelta hasta agotar los 5 huecos."""
from pathlib import Path
import sys

OLD = """        selected, features, consistency = None, None, None
        for peak in peaks:
            try:
                measured = extract(residual, peak)
                stability = transit_consistency(residual, peak)
            except ValueError as error:
                logger.debug('%s: pico %.6f no medible: %s', name, peak.period, error)
                continue
            selected, features, consistency = peak, measured, stability
            break
        if selected is None:
            stop_reason = 'no measurable independent peaks'
            break
        if features['depth_snr'] < config.min_snr or features['number_of_transits'] < config.min_transits:
            stop_reason = 'strongest remaining peak below SNR/event threshold'
            break
"""

NEW = """        selected, features, consistency = None, None, None
        weak = 0
        for peak in peaks:
            if any(_same_period_family(peak, previous) for previous in found):
                continue  # v2-C: un periodo ya encontrado no vuelve a ocupar un hueco
            try:
                measured = extract(residual, peak)
                stability = transit_consistency(residual, peak)
            except ValueError as error:
                logger.debug('%s: pico %.6f no medible: %s', name, peak.period, error)
                continue
            if measured['depth_snr'] < config.min_snr or measured['number_of_transits'] < config.min_transits:
                weak += 1  # v2-C: se prueba el siguiente pico en vez de parar
                if weak >= V2C_PEAK_TRIES:
                    break
                continue
            selected, features, consistency = peak, measured, stability
            break
        if selected is None:
            stop_reason = 'no independent peak above SNR/event threshold'
            break
"""

HELPER = '''
V2C_PEAK_TRIES = 10
V2C_FAMILY = (1.0, 2.0, 3.0, 0.5, 1 / 3)


def _same_period_family(peak, previous, same=0.02, harmonic=0.005):
    """v2-C: ¿mismo periodo que una señal ya encontrada (±2 %), o un múltiplo/divisor exacto (±0,5 %)?

    Los múltiplos usan una tolerancia estrecha: hay planetas reales cerca de la resonancia 2:1
    (cociente de periodos 2,02-2,05) y no deben confundirse con un armónico."""
    ratio = peak.period / previous.period
    return abs(ratio - 1) < same or any(abs(ratio / k - 1) < harmonic for k in V2C_FAMILY[1:])


def adaptive_mask('''


def main():
    path = Path(sys.argv[1])
    text = path.read_text(encoding='utf-8')
    if 'V2C_PEAK_TRIES' in text:
        print('ya parcheado')
        return
    assert text.count(OLD) == 1, 'el bucle de búsqueda no coincide con la v1'
    assert text.count('\ndef adaptive_mask(') == 1
    text = text.replace(OLD, NEW).replace('\ndef adaptive_mask(', HELPER, 1)
    path.write_text(text, encoding='utf-8')
    print('v2-C aplicada a', path)


if __name__ == '__main__':
    main()
