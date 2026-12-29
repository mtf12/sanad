# Hosting comparison

Facts read from the official pages on 26 December 2026. Free plans and prices change: check the page before relying on a line.
Only the last way was tried: the server on the laptop behind ngrok, and the website on Vercel (27 December 2026).

## What Sanad needs
- **Disk:** two models of 2.1 GB each, an index of 384 MB, law files of 39 MB (180 MB with all processed files), plus the image.
- **Memory, measured on the development laptop** (Apple, 8 GB, two questions, peak of the whole process):

| Models run on | Precision | First / second question | Peak memory footprint | Peak resident memory |
|---|---|---|---|---|
| GPU of the laptop | half (fp16) | 19.6 / 22.8 s and 30.4 / 22.5 s (two runs) | 7.5 - 7.6 GB | 2.5 - 2.6 GB |
| CPU, 4 threads | half (fp16) | 40.8 / 32.6 s | 5.4 GB | 3.2 GB |
| CPU, 4 threads | full (fp32) | 10.7 / 3.7 s | 3.2 GB | 4.5 GB |

  The GPU runs were slow because the laptop was swapping (over 5 GB of swap in use); earlier measurements of the same
  search were about 3 seconds after the first question. The two memory columns count different things, so plan for
  **at least 6 GB for the server** and more with PostgreSQL on the same machine.
  Full precision on a CPU gave the same found articles for both questions.
- **A server without a GPU** needs no extra setting: the CPU with full precision is the default (`MODEL_DEVICE=cpu`). A server's CPU is likely slower than the laptop's: not measured.
- One process only, and the answer of `/ask` is a stream of events (Server-Sent Events).

## Servers for the app
| Host | Free offer | Enough for the models? | Catch |
|---|---|---|---|
| [Oracle Cloud Always Free](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm) | Arm A1: up to 2 OCPU, 12 GB, 200 GB disk | yes | idle instances may be reclaimed (7 days with CPU, network and memory under 20%); "out of host capacity" can happen; the page does not say whether a card is required |
| [Hugging Face Spaces](https://huggingface.co/docs/hub/spaces-overview) | CPU Basic hardware: 2 vCPU, 16 GB, 50 GB disk that does not persist | yes | creating a Docker Space needs PRO (9 USD a month); sleeps when unused |
| [Render](https://render.com/docs/free) | 0.1 CPU, 512 MB | no | sleeps after 15 minutes; free PostgreSQL is 1 GB and expires after 30 days |
| [Google Cloud Run](https://cloud.google.com/run/pricing) | 180,000 vCPU-seconds and 360,000 GiB-seconds a month | only for short use | at 8 GiB that is about 12.5 hours a month |
| [Railway](https://railway.com/pricing) | 0.5 GB per service | no | |
| [Fly.io](https://docs.fly.io/about/pricing) | 5 USD of usage a month, needs a card | no | a 2 GB machine is 13.39 USD a month, and 2 GB is too small |
| [Koyeb](https://www.koyeb.com/pricing) | no free compute found | no | Pro is 29 USD |

## PostgreSQL
| Host | Free offer | Catch |
|---|---|---|
| In `docker-compose.yml`, on the same server | the server's own disk | you keep the backups |
| [Neon](https://neon.com/pricing) | 1 GB per project, permanent, no card | |
| [Supabase](https://supabase.com/pricing) | 500 MB | paused after 1 week without activity |

With an outside database, set `DATABASE_URL` to its address (change it in `docker-compose.yml` and remove the `db` service).

## A temporary link from the laptop
| Tool | Free offer | Works with Sanad? |
|---|---|---|
| [Cloudflare quick tunnel](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) | free, no account | **no**: it does not support Server-Sent Events, so `/ask` fails |
| ngrok ([limits](https://ngrok.com/docs/pricing-limits/free-plan-limits), [warning page](https://ngrok.com/docs/faq/browser-warning)) | 1 GB out and 20,000 requests a month | yes, tried: the events arrive one by one; visitors of the direct link see a warning page on the first GET |
| [Tailscale Funnel](https://tailscale.com/kb/1223/funnel) | free personal plan for non-commercial use, beta | unknown: a bandwidth limit without a number; Server-Sent Events not mentioned |

## Recommendation
The decision belongs to the owner of the project.
- **Permanent and free:** Oracle Cloud A1. It is the only listed free offer with enough memory and a disk that stays.
  Its 2 OCPU are likely slower than the laptop, where the search took 10.7 and then 3.7 seconds on 4 threads.
- **For a demo:** the laptop with ngrok. No server, no upload of models or data.

## Before publishing, on any host
1. Read the [terms of the official site](https://uaelegislation.gov.ae/en/legal/terms-and-conditions) again; what they said in December 2026 is in [data_sources.md](data_sources.md).
2. Get a Gemini key, run the answer evaluation and read its numbers.
3. Meet the conditions of Gemini (read on 26 December 2026 on the
   [Gemini API terms](https://ai.google.dev/gemini-api/terms)).

   Free service only:
   - people may read the content, and Google uses it to improve its products;
   - do not send sensitive or personal information;
   - not for users in the EEA, Switzerland or the UK.

   Free and paid:
   - not directed at, or likely to be accessed by, people under 18;
   - for professional or business use, not consumer use.

   The owner decides how to meet them: the paid service, limited access, or a demo only. The paid service does not
   remove the second group.

## Steps: Oracle Cloud
1. Create the account and an Arm A1 instance (2 OCPU, 12 GB, Ubuntu).
2. Open ports 80 and 443, both in the cloud network rules and in the firewall of the machine.
3. Point a domain name at the public address.
4. Install Docker with the compose plugin, and get the repository.
5. Copy to the server: `data/processed/laws/`, `data/processed/stopped_laws.json`, `data/index/` and the two model folders.
6. Fill `.env` (`POSTGRES_PASSWORD`, `GEMINI_API_KEY`, `IP_HASH_SALT`, `SITE_ADDRESS`, `MODELS_DIR`).
7. `chmod a+w data/index/.lock`, then `docker compose up -d --build`.
8. Ask one question, then check the time it takes and `docker stats`.

## Steps: demo from the laptop
1. Create an ngrok account and install ngrok.
2. In `.env`, set `TRUSTED_PROXIES=["127.0.0.1"]` and a fixed `IP_HASH_SALT`.
3. Start the server with the command in the README (keep `--no-proxy-headers --no-access-log`), then `ngrok http 8000`.
4. Try one question from another device before the demo. If the answer does not arrive, the tunnel is holding the
   events back. Also check that two devices do not share one daily limit: that would mean the visitor's address is
   not reaching the server.
5. Close ngrok after the demo.

## Steps: website on Vercel, answers from the laptop
Visitors open the Vercel address and never see the ngrok one.
1. Do steps 1 to 3 above, and put a long random `WEBSITE_KEY` in `.env`.
2. Create a Vercel project for the law texts and upload them with the command in the README.
3. Create a Vercel project from the repository: root folder `website`, production branch `production`, and two variables,
   `ANSWER_SERVER` (the ngrok address) and `WEBSITE_KEY` (the same value). A push to `production` publishes it.
4. When the laptop is off, the pages and the law texts still open, and the chat says that Sanad cannot be reached.
   Vercel waits at most 120 seconds for a quiet server; Sanad sends a ping every 5 seconds.
