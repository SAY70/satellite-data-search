---
title: 'Satellite Data Search: multi-mission scene discovery and empirical overpass forecasting for field campaigns, in Python and QGIS'
tags:
  - Python
  - QGIS
  - remote sensing
  - Earth observation
  - Sentinel-1
  - Sentinel-2
  - Landsat
  - NISAR
  - Google Earth Engine
  - field campaign planning
authors:
  - name: Suraj A. Yadav
    orcid: 0000-0002-8158-7207
    corresponding: true
    affiliation: 1
  - name: Nuwan K. Wijewardane
    orcid: 0000-0001-8962-9451
    affiliation: 1
  - name: Xin Zhang
    affiliation: 2
affiliations:
  - name: Department of Agricultural and Biological Engineering, Mississippi State University, Mississippi State, MS, United States
    index: 1
  - name: School of Environmental, Civil, Agricultural and Mechanical Engineering, University of Georgia, Athens, GA, United States
    index: 2
date: 7 December 2026
bibliography: paper.bib
---

# Summary

Field studies that use satellite images, such as measuring soil moisture or crop growth on the ground
or flying a drone over a field, need two answers before anyone leaves the office: which images already
exist for the site, and when the next ones will be taken. Today those answers are spread across
separate websites for each space agency and data archive, and the published revisit times of each
mission are often not what a particular site actually gets.

`Satellite Data Search` answers both questions for one area of interest. It searches Sentinel-1
[@torres2012gmes], Sentinel-2 [@drusch2012sentinel], Landsat 8/9 [@wulder2019current], NISAR, MODIS and
Sentinel-6 in one pass, taking each product from where it is
actually hosted: Google Earth Engine [@gorelick2017google] for products in its catalog, and NASA's Common
Metadata Repository (CMR) for archive products at the Alaska Satellite Facility, LP DAAC and PO.DAAC.
Results are merged into one table with the fraction of the area each scene covers, cloud cover and
footprint, and selected scenes can be downloaded. To plan field work it forecasts future overpasses
from the gaps between recent acquisitions over the same area, and cross-checks them against orbit
propagation from current two-line element sets (TLEs). The same Python core is used by six Jupyter
notebooks, a Streamlit dashboard and a QGIS plugin.

# Statement of need

Coordinating field measurements with satellite acquisitions is routine in agricultural, hydrological
and ecological remote sensing: ground truth for a SAR soil-moisture retrieval or for an optical
vegetation index is only useful if it is collected close in time to the overpass. Researchers
planning these campaigns face two practical problems.

First, the data are fragmented. Sentinel-2 and Landsat surface reflectance are in Earth Engine, but
Sentinel-1 SLC and GRD scenes, the provisional NISAR products, the Harmonized Landsat and Sentinel-2
(HLS) data [@claverie2018harmonized] and Sentinel-6 altimetry are distributed through different NASA
data centres, each with its own search interface. Checking what is available for one site and one
date range means visiting several portals and comparing their results by hand.

Second, nominal revisit cycles are a poor guide to when a site will actually be imaged. A site in the
overlap of two adjacent orbit tracks is imaged more often than the nominal cycle implies; Sentinel-1
acquisitions follow a tasked observation scenario rather than every possible pass
[@torres2012gmes]; constellations change as satellites are added or fail (Sentinel-1B, Sentinel-2C);
and new missions such as NISAR [@kellogg2020nisar] are still settling into routine operations.

`Satellite Data Search` is aimed at field researchers, students and analysts who need a quick,
reproducible answer for their own area of interest, from a notebook, a browser dashboard or the GIS
they already use for the study area.

# State of the field

Each archive's web portal (NASA Earthdata Search, ASF Vertex, the Copernicus Browser, USGS
EarthExplorer) searches its own holdings and does not forecast acquisitions. Python clients such as
`asf_search` [@asfsearch], `earthaccess` [@earthaccess], `pystac-client` [@pystacclient] and `eodag`
[@eodag] make individual archives scriptable, and `geemap` [@wu2020geemap] does the same for Earth
Engine, but none of them merges Earth Engine and CMR results into one table with a consistent coverage
measure, or predicts future acquisitions over an area. In QGIS [@qgis], the Semi-Automatic
Classification Plugin [@congedo2021semi] downloads and pre-processes optical imagery for land-cover
classification, and the Google Earth Engine plugin [@qgisearthengine] displays Earth Engine layers;
neither addresses multi-archive search or overpass planning. Generic satellite trackers predict
passes from orbits alone and so cannot say whether an acquisition was actually made.

We therefore built on these tools rather than replacing them. Searches use the Earth Engine API and
CMR's public search endpoint; archive downloads use `asf_search` and NASA's documented Earthdata Login
pattern; orbit propagation uses `skyfield` [@rhodes2019skyfield] with the SGP4 model
[@vallado2006revisiting]; and `geemap` is used for Earth Engine exports when it is installed. The
new contribution is the layer that joins them: one product registry spanning both catalogs, a single
coverage measure computed in Earth Engine for every scene regardless of source, and an empirical
overpass forecast with an independent orbit-based cross-check. These span several archives and three
user interfaces, so they do not fit inside any one of the existing clients.

# Software design

**One implementation, three front ends.** The core is four small modules (`sat_search`,
`sat_download`, `sat_forecast`, `sat_orbit`) of plain functions that take an area of interest and dates
and return pandas DataFrames plus a dictionary of GeoJSON footprints keyed by product and scene ID. We
chose this over a class hierarchy so the notebooks, the Streamlit dashboard and the QGIS plugin can
call the same functions and get identical results, and so the logic can be tested without any user
interface. The QGIS plugin bundles these modules at build time instead of copying their logic.

**Products are data, not code.** Every product is an entry in a registry: an Earth Engine collection
with the properties to read, or a CMR provider, short names and a regular expression for the granule
ID. Named groups in that expression (for example Sentinel-1 acquisition mode and polarization, or
NISAR orbit direction) become table columns automatically, so adding a product rarely needs new code.
Coverage of the area is computed in Earth Engine from each footprint for both sources, so scenes from
different archives can be filtered with the same threshold.

**Forecasting that reports its own uncertainty.** For each platform, `sat_forecast` takes the recent
acquisitions over the area and looks for the shortest repeating pattern in the gaps between them
(allowing one day of drift, and patterns of up to four gaps, such as Sentinel-2's alternating
intervals in overlap zones). If a pattern repeats, it is projected forward; if not, the nominal cycle is
used and the output says so, so users can see which predictions rest on observed behaviour. `sat_orbit`
gives an independent check: it propagates current TLEs from CelesTrak and reports the times when each
ground track comes within the instrument's swath half-width of the area.

**QGIS integration.** The plugin turns a polygon layer, a selection or the map extent into the area of
interest, adds results as memory layers styled by sensor, and runs network requests as QGIS background
tasks so the interface stays responsive. Because QGIS on Windows and macOS reports the QGIS program
rather than Python as `sys.executable`, the plugin locates QGIS's own interpreter before installing
missing packages, so they are installed where QGIS will import them.

**Testing.** The test suite covers revisit-pattern detection, scene filtering, CMR footprint parsing,
download path handling, AOI export and consistency between modules, and runs without network access or
credentials. Continuous integration runs it on two Python versions, and runs the plugin's tests inside
QGIS 3.44 and QGIS 4.2.

# Research impact statement

<!-- TODO (Suraj): replace this paragraph with the specific, verifiable evidence. JOSS rejects
aspirational statements. For example: "The toolkit was used to identify Sentinel-1, Sentinel-2 and
NISAR acquisitions and to schedule UAS flights for [study] in [Author et al., year, journal or
preprint DOI]." Add any other groups or projects that use it, with links. -->

`Satellite Data Search` was developed for, and is used in, the authors' field campaigns that pair
UAS and ground measurements with satellite acquisitions [TODO: cite the paper that uses the toolkit].
Version 1.0.0 is archived on Zenodo [@yadav2026satellite], and the repository includes worked examples
for a test site near Starkville, Mississippi, step-by-step PDF guides for each stage, and an offline
test suite with continuous integration.

# AI usage disclosure

<!-- TODO (Suraj): check and complete. It must cover all generative-AI use in the software,
documentation and paper, including any used before the QGIS plugin was written. -->

The QGIS plugin, its tests, the continuous-integration configuration, the optional-`geemap` change in
`sat_download`, the empty-forecast fix in `sat_orbit`, and a first draft of this paper were written with
the assistance of Claude (Anthropic; Claude Opus 5.5) in December 2026. [TODO: list any AI tools used
for the original toolkit (v1.0.0), its documentation or its PDF guides, and what they were used for.]
The authors designed the toolkit and its architecture, specified the changes, and reviewed, tested and
edited all AI-assisted code and text. The plugin was tested inside QGIS 3.34, 3.44 and 4.2, and its
outputs come from the same core functions that the existing test suite covers.

# Acknowledgements

<!-- TODO (Suraj): add funding sources and grant numbers, and state whether the sponsors had any
role in the work, as JOSS requires. -->

We thank the developers of the Earth Engine API, NASA CMR, `asf_search`, `skyfield` and QGIS, on which
this work builds.

# References
