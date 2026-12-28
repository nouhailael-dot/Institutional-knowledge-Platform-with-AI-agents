# Fix F — organization records that are groups, not one organization (30 Nov 2026)

Read-only list from the live database: **159 records** (128 Parked, 31 Verified) whose description was written as a group label by the first import. Three patterns: "Aggregate category for …", "… is an aggregate actor label used for a group of related organizations", and "Parent UN body (synthetic …)".

**Nothing has been rejected.** Some names are clearly groups ("Hydropower Operators", "Green Bond Issuers"); some are real organizations that only carry a group-label description ("Argonne National Laboratory", "Broad Institute", "Joint BioEnergy Institute", "Illinois Soybean Association"). Rejecting those would remove a real organization, so each row needs a person's call. Mark it **Reject** (a group) or **Keep** (real: its description is replaced on its next update).

Verified ones (31) were verified by someone on the team; check with them before rejecting.

The reject goes through the backend's own writer (Ismail's; the one Directory Delete uses), dry-run first.

Records whose description says "… is included in the [hub] …" (338) are placeholder descriptions of real organizations, not groups — not listed here.

Until then, Ask is told not to present a group as one organization (rule 5 in `src/generate.py`).

| # | Name | Status | Category | Description pattern | Reject / Keep |
|---|---|---|---|---|---|
| 1 | Agrochemical Research Labs | Verified | research_center | … is an aggregate actor label | |
| 2 | Battery Materials Startups | Verified | startup | … is an aggregate actor label | |
| 3 | Carbon Capture Projects | Verified | company | … is an aggregate actor label | |
| 4 | Carbon Capture Research Labs | Verified | research_center | … is an aggregate actor label | |
| 5 | Carbon Removal Startups | Verified | startup | … is an aggregate actor label | |
| 6 | Climate Venture Capital Firms | Verified | investor | … is an aggregate actor label | |
| 7 | Digital Health Labs | Verified | research_center | … is an aggregate actor label | |
| 8 | Direct Lithium Extraction Companies | Verified | company | … is an aggregate actor label | |
| 9 | Dow (Midwest Operations) | Verified | company | … is an aggregate actor label | |
| 10 | Environmental Justice Programs | Verified | foundation_nonprofit | … is an aggregate actor label | |
| 11 | Food Science Pilot Plant | Verified | research_center | … is an aggregate actor label | |
| 12 | Geological Survey Programs | Verified | government | … is an aggregate actor label | |
| 13 | Horticulture Section | Verified | research_center | … is an aggregate actor label | |
| 14 | Hospital Systems Research Labs | Verified | research_center | … is an aggregate actor label | |
| 15 | Materials Science Labs | Verified | research_center | … is an aggregate actor label | |
| 16 | MD Anderson Research Programs | Verified | research_center | … is an aggregate actor label | |
| 17 | Mine Reclamation Programs | Verified | government | … is an aggregate actor label | |
| 18 | Mineral Processing Facilities | Verified | company | … is an aggregate actor label | |
| 19 | Mineral Processing Labs | Verified | research_center | … is an aggregate actor label | |
| 20 | Mining Automation Technology Firms | Verified | association_network | … is an aggregate actor label | |
| 21 | Northwestern Environmental Engineering Programs | Verified | research_center | … is an aggregate actor label | |
| 22 | Offshore Wind Planning Bodies | Verified | association_network | … is an aggregate actor label | |
| 23 | Plant Sciences Department | Verified | government | … is an aggregate actor label | |
| 24 | Regional Ag-Tech Startups | Verified | startup | … is an aggregate actor label | |
| 25 | Soil Health Laboratory | Verified | research_center | … is an aggregate actor label | |
| 26 | Water-Tech Startups (California) | Verified | startup | … is an aggregate actor label | |
| 27 | Argonne National Laboratory | Parked | national_laboratory | … is an aggregate actor label | |
| 28 | BASF (Regional Operations) | Parked | company | … is an aggregate actor label | |
| 29 | BASF Midwest Research Operations | Parked | company | … is an aggregate actor label | |
| 30 | Baylor Translational Research Programs | Parked | university_academic | … is an aggregate actor label | |
| 31 | BioSTL Innovation Programs | Parked | innovation_platform | … is an aggregate actor label | |
| 32 | Broad Institute | Parked | research_center | … is an aggregate actor label | |
| 33 | Broad Institute AI programs | Parked | research_center | … is an aggregate actor label | |
| 34 | Catalysis Research Labs | Parked | research_center | … is an aggregate actor label | |
| 35 | Chemours Research Facilities | Parked | company | … is an aggregate actor label | |
| 36 | Clayton Valley Lithium Operations | Parked | company | … is an aggregate actor label | |
| 37 | Climate Data Centers | Parked | national_laboratory | … is an aggregate actor label | |
| 38 | CMU Energy Systems Programs | Parked | university_academic | … is an aggregate actor label | |
| 39 | Coastal Resilience Programs | Parked | national_laboratory | … is an aggregate actor label | |
| 40 | Cortex Startup Incubation Programs | Parked | innovation_platform | … is an aggregate actor label | |
| 41 | Critical Minerals Research Programs | Parked | national_laboratory | … is an aggregate actor label | |
| 42 | Desert Agriculture Research Programs | Parked | national_laboratory | … is an aggregate actor label | |
| 43 | Dow Texas Operations (Freeport) | Parked | company | … is an aggregate actor label | |
| 44 | ERCOT grid research programs | Parked | government | … is an aggregate actor label | |
| 45 | Federal Anchors | Parked | government | … is an aggregate actor label | |
| 46 | Greentown Labs Bay Area | Parked | innovation_platform | … is an aggregate actor label | |
| 47 | Greentown Labs Houston | Parked | innovation_platform | … is an aggregate actor label | |
| 48 | Illinois Corn Growers Association | Parked | association_network | … is an aggregate actor label | |
| 49 | Illinois Soybean Association | Parked | association_network | … is an aggregate actor label | |
| 50 | Industrial Catalysis Labs | Parked | research_center | … is an aggregate actor label | |
| 51 | John Deere (Midwest Operations) | Parked | company | … is an aggregate actor label | |
| 52 | Joint BioEnergy Institute | Parked | national_laboratory | … is an aggregate actor label | |
| 53 | Kennecott Smelter Operations | Parked | company | … is an aggregate actor label | |
| 54 | Midwest Alliance for Clean Hydrogen | Parked | association_network | … is an aggregate actor label | |
| 55 | Mining Automation Programs | Parked | national_laboratory | … is an aggregate actor label | |
| 56 | Minnesota Materials Chemistry Programs | Parked | university_academic | … is an aggregate actor label | |
| 57 | Missouri Department of Agriculture | Parked | government | … is an aggregate actor label | |
| 58 | Missouri Plant Science Consortium | Parked | association_network | … is an aggregate actor label | |
| 59 | MIT Lincoln Laboratory | Parked | national_laboratory | … is an aggregate actor label | |
| 60 | Molybdenum Production Facilities | Parked | company | … is an aggregate actor label | |
| 61 | NCAR Climate Modeling Programs | Parked | national_laboratory | … is an aggregate actor label | |
| 62 | Northwestern Clinical Research Programs | Parked | university_academic | … is an aggregate actor label | |
| 63 | Nutrien (Regional Operations) | Parked | company | … is an aggregate actor label | |
| 64 | Ørsted (Massachusetts Projects) | Parked | company | … is an aggregate actor label | |
| 65 | Precision medicine initiatives | Parked | national_laboratory | … is an aggregate actor label | |
| 66 | Precision Medicine Labs | Parked | national_laboratory | … is an aggregate actor label | |
| 67 | Process Systems Engineering Labs | Parked | research_center | … is an aggregate actor label | |
| 68 | Rock Mechanics Labs | Parked | research_center | … is an aggregate actor label | |
| 69 | Solar Research Facilities | Parked | national_laboratory | … is an aggregate actor label | |
| 70 | Subsurface Imaging Labs | Parked | startup | … is an aggregate actor label | |
| 71 | Subsurface Modeling Labs | Parked | research_center | … is an aggregate actor label | |
| 72 | Sustainable Finance Labs | Parked | foundation_nonprofit | … is an aggregate actor label | |
| 73 | Texas Heart Institute | Parked | hospital_clinical | … is an aggregate actor label | |
| 74 | Texas Heart Institute Programs | Parked | hospital_clinical | … is an aggregate actor label | |
| 75 | Texas International Educational Consortium | Parked | association_network | … is an aggregate actor label | |
| 76 | UCLA Sustainability Programs | Parked | university_academic | … is an aggregate actor label | |
| 77 | Urban Sustainability Labs | Parked | research_center | … is an aggregate actor label | |
| 78 | USC Viterbi AI Labs | Parked | university_academic | … is an aggregate actor label | |
| 79 | Wisconsin Polymer Research Programs | Parked | university_academic | … is an aggregate actor label | |
| 80 | Coastal Desalination Initiatives | Verified | company | Aggregate category for … | |
| 81 | Hydrogen and Fuel Cell Research Programs | Verified | national_laboratory | Aggregate category for … | |
| 82 | Hydrogen Research Initiatives | Verified | research_center | Aggregate category for … | |
| 83 | Lithium Extraction Research Initiatives | Verified | research_center | Aggregate category for … | |
| 84 | Sustainable Finance Initiatives | Verified | foundation_nonprofit | Aggregate category for … | |
| 85 | Argonne National Laboratory Catalysis Programs | Parked | national_laboratory | Aggregate category for … | |
| 86 | Bayer Crop Science (regional presence) | Parked | company | Aggregate category for … | |
| 87 | Bayer Crop Science R&D Facilities | Parked | company | Aggregate category for … | |
| 88 | Baylor College of Medicine Research Centers | Parked | university_academic | Aggregate category for … | |
| 89 | Boston Children’s Research Labs | Parked | research_center | Aggregate category for … | |
| 90 | California Green Chemistry Initiative Programs | Parked | government | Aggregate category for … | |
| 91 | Carbon Mineralization Research Initiatives | Parked | research_center | Aggregate category for … | |
| 92 | Cardiovascular research institutes | Parked | research_center | Aggregate category for … | |
| 93 | Cardiovascular Research Institutes Digital Health & Innovation | Parked | research_center | Aggregate category for … | |
| 94 | Carnegie Mellon University Energy Programs | Parked | university_academic | Aggregate category for … | |
| 95 | Central Arizona Project governance bodies | Parked | government | Aggregate category for … | |
| 96 | City of Seattle Office of Economic Development AI initiatives | Parked | government | Aggregate category for … | |
| 97 | Climate Adaptation Research Initiatives | Parked | research_center | Aggregate category for … | |
| 98 | Climate Data and Modeling Platforms | Parked | research_center | Aggregate category for … | |
| 99 | College of ACES research programs | Parked | university_academic | Aggregate category for … | |
| 100 | Cornell Tech (Health Tech initiatives) | Parked | research_center | Aggregate category for … | |
| 101 | Cornell Tech Urban Systems Programs | Parked | research_center | Aggregate category for … | |
| 102 | DARPA-Funded AI Programs (CMU) | Parked | research_center | Aggregate category for … | |
| 103 | Green Bond Issuers | Parked | association_network | Aggregate category for … | |
| 104 | Green Chemistry Initiatives | Parked | foundation_nonprofit | Aggregate category for … | |
| 105 | Green Finance Research Initiatives | Parked | research_center | Aggregate category for … | |
| 106 | Greentown Labs Houston Energy and Materials Innovation Programs | Parked | research_center | Aggregate category for … | |
| 107 | Grid-Scale Battery Storage Projects | Parked | company | Aggregate category for … | |
| 108 | Groundwater Sustainability Agencies | Parked | government | Aggregate category for … | |
| 109 | Hydropower Operators | Parked | company | Aggregate category for … | |
| 110 | Industrial Carbon Capture Pilot Facilities | Parked | company | Aggregate category for … | |
| 111 | Lawrence Berkeley National Laboratory Energy Biosciences Programs | Parked | national_laboratory | Aggregate category for … | |
| 112 | Major Texas Livestock & Row-Crop Producers | Parked | association_network | Aggregate category for … | |
| 113 | Marcellus Shale Operators | Parked | association_network | Aggregate category for … | |
| 114 | Mass General Brigham AI initiatives | Parked | research_center | Aggregate category for … | |
| 115 | Materials Research Science and Engineering Centers (MRSEC – regional sites) | Parked | national_laboratory | Aggregate category for … | |
| 116 | MD Anderson Cancer Research Programs | Parked | research_center | Aggregate category for … | |
| 117 | Midwest Row-Crop Producers (Corn & Soy Systems) | Parked | association_network | Aggregate category for … | |
| 118 | Mining Automation Research Initiatives | Parked | research_center | Aggregate category for … | |
| 119 | Mount Sinai Biomedical Research Institutes | Parked | research_center | Aggregate category for … | |
| 120 | NC State Soil Science Programs | Parked | research_center | Aggregate category for … | |
| 121 | Neuroscience institutes | Parked | research_center | Aggregate category for … | |
| 122 | NSF AI Institutes (Boston-based) | Parked | research_center | Aggregate category for … | |
| 123 | Nuclear Power Operators (Midwest) | Parked | association_network | Aggregate category for … | |
| 124 | Offshore wind planning authorities | Parked | government | Aggregate category for … | |
| 125 | Ore-Sorting Technology Providers | Parked | association_network | Aggregate category for … | |
| 126 | Petrochemical Complexes | Parked | company | Aggregate category for … | |
| 127 | Polymer Research Institutes | Parked | research_center | Aggregate category for … | |
| 128 | Population Health Institutes | Parked | research_center | Aggregate category for … | |
| 129 | Regional specialty polymer and advanced material manufacturers | Parked | company | Aggregate category for … | |
| 130 | Regional Zinc Producers | Parked | association_network | Aggregate category for … | |
| 131 | Research Institutes | Parked | research_center | Aggregate category for … | |
| 132 | Sacramento & Central Valley Specialty Crop Producers | Parked | company | Aggregate category for … | |
| 133 | Stanford Sustainable Chemical Engineering Labs | Parked | research_center | Aggregate category for … | |
| 134 | State Environmental Agencies (Michigan, Wisconsin, Illinois) | Parked | government | Aggregate category for … | |
| 135 | Texas A&M AgriLife Research & Extension Centers | Parked | research_center | Aggregate category for … | |
| 136 | Texas A&M Engineering Extension Service Industrial Chemical Safety and Process Programs | Parked | research_center | Aggregate category for … | |
| 137 | Texas A&M Water Programs | Parked | research_center | Aggregate category for … | |
| 138 | U.S. Department of Energy (Regional Presence) | Parked | research_center | Aggregate category for … | |
| 139 | UC ANR Research & Extension Centers | Parked | research_center | Aggregate category for … | |
| 140 | UC Davis Biomass Conversion Labs | Parked | research_center | Aggregate category for … | |
| 141 | UC Davis Water Chemistry and Membrane Labs | Parked | research_center | Aggregate category for … | |
| 142 | UCLA AI & Data Science programs | Parked | research_center | Aggregate category for … | |
| 143 | University of Illinois Energy Programs | Parked | university_academic | Aggregate category for … | |
| 144 | University of Missouri Plant Science Programs | Parked | university_academic | Aggregate category for … | |
| 145 | Upstate NY Specialty Crop Producers | Parked | association_network | Aggregate category for … | |
| 146 | UTHealth Clinical Research Institutes | Parked | research_center | Aggregate category for … | |
| 147 | UW AI Centers & Initiatives (AI, robotics, ethical AI, accessibility) | Parked | research_center | Aggregate category for … | |
| 148 | UW Paul G. Allen School AI Centers & Initiatives | Parked | research_center | Aggregate category for … | |
| 149 | Wind Farm Operators (Texas) | Parked | company | Aggregate category for … | |
| 150 | Departments and Offices | Parked | association_network | Parent UN body (synthetic) | |
| 151 | ECONOMIC AND SOCIAL COUNCIL | Parked | association_network | Parent UN body (synthetic) | |
| 152 | Functional Commissions | Parked | association_network | Parent UN body (synthetic) | |
| 153 | Funds and Programmes | Parked | association_network | Parent UN body (synthetic) | |
| 154 | Intergovernmental and Expert Bodies | Parked | association_network | Parent UN body (synthetic) | |
| 155 | Regional Commissions | Parked | association_network | Parent UN body (synthetic) | |
| 156 | Research and Training | Parked | association_network | Parent UN body (synthetic) | |
| 157 | SECRETARIAT | Parked | association_network | Parent UN body (synthetic) | |
| 158 | SPECIALIZED AGENCIES | Parked | association_network | Parent UN body (synthetic) | |
| 159 | UNITED NATIONS GENERAL ASSEMBLY | Parked | association_network | Parent UN body (synthetic) | |
