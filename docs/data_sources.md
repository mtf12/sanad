# Data sources

## Source
All law texts come from the official UAE legislation site, [uaelegislation.gov.ae](https://uaelegislation.gov.ae/ar)
(Arabic pages). Every law in Sanad keeps the link of its page there.

- **812 laws in 16 categories.** The site's category "government work organization" (1,367 more) is left out.
- **Files:** for each law the saved page (JSON) and its PDF, and 283 PDF files of tables and annexes.
- **When:** the files were downloaded outside this project and hold no download date. The copy on the development
  laptop is dated 24 December 2026. Laws change; nothing updates the library by itself.
- The files are not in the repository (`data/` is ignored by git).

| Category | Laws | Category | Laws |
|---|---|---|---|
| Industry and technical standards | 150 | Justice and judiciary | 34 |
| Finance and banking | 118 | Energy, transport and infrastructure | 22 |
| Economy and business | 88 | Education | 18 |
| Residence, work and professions | 66 | Telecom, technology and space | 15 |
| Health | 62 | Culture and media | 15 |
| Family and society | 55 | Religious affairs | 14 |
| Security and safety | 54 | Sports | 9 |
| Environment and natural resources | 51 | | |
| Tax | 41 | | |

## What comes from the page and what from the PDF
| From the web page | From the PDF files |
|---|---|
| article texts and titles, parts and chapters | annexes and annex tables |
| tables inside an article | articles of the issuing decree |
| law name, number, year, category, dates, status, amendment count | |

The page text is the one used and shown. 810 laws are searchable; 2 are listed with their official link only,
because their pages could not be read reliably (Cabinet Resolution 79 of 2023 and Cabinet Resolution 8 of 2005).

## Differences between the page and the PDF
The two were compared article by article: 93 important unexplained differences were found, about 21 of them real
and the rest mistakes in reading the PDF. Nothing was corrected silently. Three of the real ones change the meaning
or the amounts; they are listed, with the missing articles and other known gaps, in [limitations.md](limitations.md).

## The right to use the texts
**This is not a legal conclusion. It records what was found, for the owner of the project to decide.**

- Federal Decree-Law 38 of 2021 on copyright, article 3
  ([text in the library](https://uaelegislation.gov.ae/ar/legislations/1534)), says protection does not cover
  official documents, in any language, such as the texts of laws, regulations and decisions.
- The same article says that **collections** of such documents are protected when their collection or arrangement,
  or any effort in them, is original.
- The [terms and conditions of the site](https://uaelegislation.gov.ae/en/legal/terms-and-conditions) were read on
  28 and 29 December 2026:
  - no clause about copying the texts or about automated reading of them;
  - links to the site are allowed, showing it inside frames is not;
  - the site must not be overloaded, and no false statement may be made in the name of the General Secretariat;
  - the footer says "all rights reserved".

This is a reading, not legal advice. Terms change: read them again before a new use of the texts.
