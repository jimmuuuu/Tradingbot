# Bundled historical market data

The CSVs are the last 930 data rows of the matching ticker files in version 3 of Boris Marjanovic’s [Huge Stock Market Dataset](https://www.kaggle.com/datasets/borismarjanovic/price-volume-data-for-all-us-stocks-etfs). The selection runs from March 7, 2014 through November 10, 2017 for each ticker. CSV field names and values follow the archive. Prices use the publisher’s split and dividend adjustments. The analysis engine ignores the `OpenInt` field for these equities and ETFs.

The publisher’s [dataset metadata](https://api.kaggle.com/v1/datasets/view/borismarjanovic/price-volume-data-for-all-us-stocks-etfs) declares [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/). The dashboard dates and labels these prices as historical. The archive never generates a new forward signal or webhook delivery.
