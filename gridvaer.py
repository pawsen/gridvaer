#!/usr/bin/env python3
from __future__ import annotations

import argparse
import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import List, Optional

import requests
import matplotlib.pyplot as plt
import matplotlib.dates as mdates


"""Read about the nve api

https://api.nve.no/doc/gridtimeseries-data-gts/

Example
https://gts.nve.no/api/GridTimeSeries/474663/7568895/2026-03-15/2026-03-20/rr3h.json
"""

BASE_URL = "https://gts.nve.no/api/GridTimeSeries"


@dataclass
class SeriesData:
    theme: str
    full_name: str
    nodata: float
    x: int
    y: int
    start_date: datetime
    end_date: datetime
    unit: str
    time_resolution_minutes: int
    altitude: Optional[float]
    data: List[Optional[float]]

    @property
    def timestamps(self) -> List[datetime]:
        return [
            self.start_date + timedelta(minutes=self.time_resolution_minutes * i)
            for i in range(len(self.data))
        ]


def parse_nve_datetime(s: str) -> datetime:
    # Example: "15.03.2026 00:00:00"
    return datetime.strptime(s, "%d.%m.%Y %H:%M:%S")


def fetch_theme(
    x: int, y: int, start: str, end: str, theme: str, fmt: str = "json"
) -> SeriesData:
    url = f"{BASE_URL}/{x}/{y}/{start}/{end}/{theme}.{fmt}"
    response = requests.get(url, timeout=30)
    response.raise_for_status()
    payload = response.json()

    nodata = payload["NoDataValue"]
    raw_data = payload["Data"]

    cleaned: List[Optional[float]] = []
    for value in raw_data:
        if value == nodata:
            cleaned.append(None)
        else:
            cleaned.append(float(value))

    return SeriesData(
        theme=payload["Theme"],
        full_name=payload["FullName"],
        nodata=float(nodata),
        x=int(payload["X"]),
        y=int(payload["Y"]),
        start_date=parse_nve_datetime(payload["StartDate"]),
        end_date=parse_nve_datetime(payload["EndDate"]),
        unit=str(payload["Unit"]),
        time_resolution_minutes=int(payload["TimeResolution"]),
        altitude=float(payload["Altitude"])
        if payload.get("Altitude") is not None
        else None,
        data=cleaned,
    )


def validate_same_time_axis(series_list: List[SeriesData]) -> None:
    if not series_list:
        return

    first = series_list[0]
    for s in series_list[1:]:
        if (
            s.start_date != first.start_date
            or s.time_resolution_minutes != first.time_resolution_minutes
            or len(s.data) != len(first.data)
        ):
            raise ValueError(
                f"Time axis mismatch between {first.theme} and {s.theme}. "
                "The API responses do not align."
            )


def meteorological_to_uv(direction_deg_from: Optional[float]) -> tuple[float, float]:
    """
    Convert meteorological wind direction to vector for plotting.

    Meteorological convention:
    - 0°   = wind FROM north
    - 90°  = wind FROM east
    - 180° = wind FROM south
    - 270° = wind FROM west

    For plotting arrows, we usually want the arrow to point toward where the wind blows TO.
    """
    if direction_deg_from is None:
        return (0.0, 0.0)

    theta_to = math.radians((direction_deg_from + 180.0) % 360.0)
    u = math.sin(theta_to)  # east-west
    v = math.cos(theta_to)  # north-south
    return (u, v)


def build_arrow_components(
    directions: List[Optional[float]],
) -> tuple[List[float], List[float]]:
    u_list: List[float] = []
    v_list: List[float] = []
    for d in directions:
        u, v = meteorological_to_uv(d)
        u_list.append(u)
        v_list.append(v)
    return u_list, v_list


def make_figure(
    wind_speed: SeriesData,
    wind_dir: SeriesData,
    temperature: SeriesData,
    precipitation: SeriesData,
    title: Optional[str] = None,
) -> plt.Figure:
    validate_same_time_axis([wind_speed, wind_dir, temperature, precipitation])

    times = wind_speed.timestamps
    u, v = build_arrow_components(wind_dir.data)

    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(14, 8), sharex=True, constrained_layout=True
    )

    # Upper plot
    wind_speed_values = [float("nan") if x is None else x for x in wind_speed.data]
    ax1.plot(times, wind_speed_values, linewidth=1.8, label="Wind speed")
    ax1.set_ylabel(f"Wind speed ({wind_speed.unit})")
    ax1.grid(True, alpha=0.3)

    plot_title = title
    if plot_title is None:
        alt_text = (
            f", altitude {wind_speed.altitude:.0f} m"
            if wind_speed.altitude is not None
            else ""
        )
        plot_title = f"Weather for UTM33 ({wind_speed.x}, {wind_speed.y}){alt_text}"
    ax1.set_title(plot_title)

    valid_speeds = [x for x in wind_speed.data if x is not None]
    y_max = max(valid_speeds) if valid_speeds else 1.0
    arrow_y = [y_max * 1.08 for _ in times]
    x_num = mdates.date2num(times)

    ax1.quiver(
        x_num,
        arrow_y,
        u,
        v,
        angles="uv",
        scale_units="height",
        scale=18,
        width=0.003,
        headwidth=3,
        headlength=4,
        headaxislength=3.5,
    )
    ax1.set_ylim(0, y_max * 1.25 if y_max > 0 else 1.0)

    # Lower plot
    precip_values = [0.0 if x is None else x for x in precipitation.data]
    temp_values = [float("nan") if x is None else x for x in temperature.data]

    bar_width_days = precipitation.time_resolution_minutes / (60 * 24) * 0.8
    ax2.bar(times, precip_values, width=bar_width_days, label="Precipitation")
    ax2.set_ylabel(f"Precipitation ({precipitation.unit})")
    ax2.grid(True, alpha=0.3)

    ax2_temp = ax2.twinx()
    ax2_temp.plot(times, temp_values, linewidth=1.6, label="Temperature")
    ax2_temp.set_ylabel(f"Temperature ({temperature.unit})")

    locator = mdates.AutoDateLocator()
    formatter = mdates.DateFormatter("%d.%m\n%H:%M")
    ax2.xaxis.set_major_locator(locator)
    ax2.xaxis.set_major_formatter(formatter)

    return fig


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Plot wind, temperature and precipitation from NVE GridTimeSeries API."
    )
    parser.add_argument("--x", type=int, required=True, help="UTM33 X coordinate")
    parser.add_argument("--y", type=int, required=True, help="UTM33 Y coordinate")
    parser.add_argument("--start", required=True, help="Start date, format YYYY-MM-DD")
    parser.add_argument("--end", required=True, help="End date, format YYYY-MM-DD")
    parser.add_argument(
        "--out",
        default=None,
        help="Output PNG path. If omitted, plot is shown interactively.",
    )
    parser.add_argument(
        "--interactive", action="store_true", help="Show interactive plot window."
    )
    parser.add_argument("--title", default=None, help="Optional plot title")
    args = parser.parse_args()

    wind_speed = fetch_theme(args.x, args.y, args.start, args.end, "windSpeed10m3h")
    wind_dir = fetch_theme(args.x, args.y, args.start, args.end, "windDirection10m3h")
    temperature = fetch_theme(args.x, args.y, args.start, args.end, "tm3h")
    precipitation = fetch_theme(args.x, args.y, args.start, args.end, "rr3h")

    fig = make_figure(
        wind_speed=wind_speed,
        wind_dir=wind_dir,
        temperature=temperature,
        precipitation=precipitation,
        title=args.title,
    )
    should_show = args.interactive or args.out is None

    if args.out:
        fig.savefig(args.out, dpi=150)
        print(f"Saved plot to {args.out}")

    if should_show:
        plt.show()
    else:
        plt.close(fig)


if __name__ == "__main__":
    main()
