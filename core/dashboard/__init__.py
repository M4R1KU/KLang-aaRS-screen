"""The dashboard (home page): an overview of the Boltz screen that can be filtered and coloured on demand.

Nothing is copied or precomputed: a request reads the Boltz tables (jobs, the top-ranked structure of every prediction, and, only where a page needs them, the structure metrics),
applies the filters and draws all graphs from the rows.

    data       reading the jobs, predictions and metrics from the tables; the rows that match the filters; the values the filter form offers
    filters    the Filters of the page: the query string, whether a job passes
    grouping   what the diagrams can be coloured by (the parent scaffold, the organism ...) and the colour of each group
    analysis   the numbers behind the graphs (plain functions on rows)
    charts     generic charts on the report Figure primitives (histogram, columns, dot rows, heatmap, scatter; stacked or coloured by group)
    view       the page's content: analysis + charts for a Selection

A new graph is an analysis function, a call in ``view`` and a place in ``frontend/src/pages/Dashboard.tsx``; a new filter is a field of ``Filters`` (and its test in
``Filters.matches``) and a control in ``JobFilterForm.tsx``; a new attribute to filter or colour by is a field of ``JobRow`` and a line in ``data.read_jobs``.
"""
