# Reachability dataset (Sprint 08, Objective 3)

Tuesday 19/01/2027, six departures every 5 minutes from 12:00 to 12:25, snapshot `gtfs_fp2027_20261215`.
Every one of the 34,735 stations is an origin; destinations are the 23,490 places in Switzerland.
R is the median over the departures, "typical" reach counts places reached at no fewer than 3 of 6.
Built in 43 s, 570 MB peak (`python -m ingestion.transform.access_dataset 2027-01-19`).

## Results

| Origin | R30 | R60 | R90 |
| --- | ---: | ---: | ---: |
| Zürich HB | 673 | 3,090 | 6,368 |
| Zürich Stadelhofen | 626 | 2,739 | 5,822 |
| Zürich Oerlikon | 575 | 2,579 | 5,420 |

* 7.5% of the 25,563 Swiss stations reach no place within 60 min; 13.7% reach fewer than 10.
  The least connected are cable-car stops and rural stops with a single trip.
* Median R60 by canton: ZH 678, BS 558, GE 474 at the top; OW 17, UR 24.5, GR 26, VS 30.5 at the bottom.
  The share of stations with R60 = 0 is 21% in OW and 20% in UR, against 0.5% in GE.
* Network share (pairs of origin station and destination place): 0.18% within 30 min, 1.2% within 60, 4.3% within 90.

## Inequality: read the resolution

Land-weighted Gini of R60 over H3 cells; a land cell with no station counts as R = 0.

| Resolution | Cells | Land cells with no station | Gini R30 | Gini R60 | Gini R90 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 6 | 1,331 | 18% | 0.68 | 0.69 | 0.67 |
| 7 | 8,726 | 47% | 0.80 | 0.79 | 0.77 |
| 8 | 59,317 | 80% | 0.93 | 0.92 | 0.91 |

The coefficient rises with finer cells because more land cells hold no station. It measures how much land has no
service together with how unevenly the rest is served; restricted to cells with a station it is 0.62-0.64 at all three
resolutions. The page shows all three and says so; none is a headline.

## Checks (raise, nothing written)

R30 ≤ R60 ≤ R90 per origin and departure; R90 within the origin's weakly connected component; Σ typical reach over
origins = Σ A over destinations at every τ (1,064,998 / 7,426,017 / 26,587,547).

## Limits

See ADR 0024: every change is 120 s, no first or last mile, frequency templates expanded as exact, no real time.
Station counts per cell are not population; Gini here is geographical.
