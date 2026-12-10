"""
Detektor "zacięty zawor" - zgodnie z ałożeniami projektu: zauwazalnej reakcji przepływu
mimo istotnej zniamy sygnału sterującego (0-100%).

Algorytm regułowy (bez treningu/ML): kazda zalogowana zmiana sygnału sterującego jest traktowana jako potencjalne zdarzenie.
Jeśli zmiana przekraca control_threshold (punkty %), sprawdzamy czy przepływ zmienil sie wystarczająco (flow_treshold) w oknie reaction_window_seconds po tym
zdarzeniu. Jesli nie - zglaszamy zacięcie.

feature_columns[0] = sygnał sterujacy (0-100)
feature_columns[1] = przepływ
"""

import numpy as np
import pandas as pd

from .base import BaseAlgorithm
from data_loader import timestamps_to_ms

class StuckValveAlgorithm(BaseAlgorithm):
    name = "stuck_valve"

    def __init__(self, control_threshold: float = 3.0,
                 flow_threshold_fraction: float = 0.02,
                 reaction_window_seconds: float = 1800.0):
        #control_threshold - minimalna zmiana sygnału sterującego w 5
        #miedzy dwoma kolejnymi zalogowanymi próbkami, zebu uznać to za
        #istotna zmiane sygnału wymagającą reakcji przepływu
        self.control_threshold = control_threshold

        #flow_threshold_fraction - minimalna oczekiwana zmiana przeplywu, 
        #wyrazona jako czesc calego zakresu przeplywu w tym zbiorze danych
        #(np. 0.02 = 2% zakresu). Wzgledny próg, nieabsolutny - dziala 
        #niezaleznie od jednostek/skali konkretnego zaworu
        self.flow_threshold_fraction = flow_threshold_fraction

        #ileczasu(s) po zmianie sygnału sterującego dajemy przepływowi na zareagowanie, zanim uznam to za zaciecie
        self.reaction_window_seconds = reaction_window_seconds

    def run (self, df:pd.DataFrame, feature_columns :list[str],
             target_column:str | None = None) -> dict:
        if len (feature_columns) < 2:
            return self.to_result_dict(
                status="error",
                error_message="Detektor zacięcia wymaga dwóch kolumn: "
                                "feature-columns = [sygnal_sterujacy, przeplyw].",
            )
        control_column, flow_column = feature_columns[0], feature_columns[1]

        try:
            data = df[["timestamp", control_column, flow_column]].dropna().sort_values("timestamp")
            if data.empty:
                return self.to_result_dict(
                    status="error",
                    error_message="Brak kompletnych danych dla sygnału sterującego i przepływu.",
                )
            data = data.copy()
            data["timestamp"] = timestamps_to_ms(data["timestamp"])
            rows = data.to_dict("records")

            flow_values = data[flow_column].to_numpy(dtype=float)
            flow_range = float(flow_values.max() - flow_values.min())
            flow_threshold = max(flow_range * self.flow_threshold_fraction, 1e-9)
            reaction_window_ms = self.reaction_window_seconds * 1000

            anomalies = []
            for i in range(1, len(rows)):
                delta_u = rows[i][control_column] - rows[i-1][control_column]
                if abs(delta_u) < self.control_threshold:
                    continue

                #szukam najwiekszego odchylenia przeplywu w oknie reakcji,
                #zaczynajac od wartosci przeplywu w momencie zdarenia
                event_timestamp = rows[i]["timestamp"]
                flow_at_event = rows[i][flow_column]
                max_deviation = 0.0

                j = i
                while j + 1 < len(rows) and rows [j+1]["timestamp"] - event_timestamp <= reaction_window_ms:
                    j += 1
                    max_deviation = max(max_deviation, abs(rows[j][flow_column] - flow_at_event))

                if max_deviation < flow_threshold:
                    anomalies.append({
                        "timestamp": float (event_timestamp),
                        "value": float (flow_at_event),
                        "score": float (abs(delta_u)),

                    })
            return self.to_result_dict(
                anomalies=anomalies,
                metadata={
                    "control_threshold": self.control_threshold,
                    "flow_threshold_fraction": self.flow_threshold_fraction,
                    "flow_threshold": flow_threshold,
                    "reaction_window_seconds": self.reaction_window_seconds,
                    "event_checked": len(rows) - 1,
                    "stuck_events_found": len(anomalies),
                },
                
            )
        except Exception as e:
            return self.to_result_dict(status="error", error_message=str(e))
        