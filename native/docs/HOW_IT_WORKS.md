# How OfferVerify Works

A plain-language guide for HR, managers and new teammates.
It describes the checker exactly as it runs today (Sonnet 5.5, all new checks switched on).
Where something is uncertain, the guide says so.

---

## 1. The big picture

### From upload to report, step by step

1. **You upload a PDF.** Files up to 50 MB are accepted.
2. **Have we seen this file today?** If the exact same file was already checked today, you get the saved result instantly. There is no AI call and no charge. A new day means a fresh check, because the letter's age changes every day.
3. **The file is read without any AI.** The checker pulls out:
   - the text, if the PDF has a text layer;
   - the file's hidden details (metadata): which program made it, when it was created and modified, who the author is;
   - structural traces of forgery, edits, scam phrases, unfilled template blanks and embedded digital signatures.
4. **Scans and photos are transcribed.** If the PDF has no real text (a scan or a phone photo), the AI reads the page images and types out the text. This is called OCR.
5. **One AI call reads the letter.** The AI (Claude Sonnet 5.5) gets the letter text, a few page images and the forensic facts from step 3. It then:
   - copies out the key details (company, candidate, dates, every salary amount);
   - gives 8 of the 9 scores;
   - lists anything odd it noticed, using a fixed list of codes.
6. **Online checks.** The checker:
   - looks up the company's web domain;
   - looks for the company online;
   - finds the company's official website independently and compares the letter's contact details with it.
7. **Fixed rules decide everything else.** They check the salary arithmetic, the dates and the signature, raise flags with fixed colours, and decide the verdict.
8. **You get a report** in three forms: the web page, a downloadable PDF and a saved HTML copy.

### Who does what

| The AI model (reads, copies, describes) | Fixed rules (calculate, compare, decide) |
|---|---|
| Copies company, candidate, role, dates, salary amounts and signatory **exactly as printed** | Checks that copied amounts and quotes really appear in the letter |
| Transcribes scans and photos (OCR) | Does **all** salary arithmetic (sums, net, CTC, monthly vs annual) |
| Scores 8 pillars: how the letter looks and reads | Scores the 9th pillar (online presence) from real lookups |
| Notes odd things using a closed list of codes (e.g. "names differ", "salary implausible") | Checks every date (age, contract end, file created after joining) |
| Says whether an e-sign box is **visible** on the page | Checks whether a digital signature is **really embedded** and intact |
| | Detects forgery structures, scam phrases and unfilled blanks |
| | Gives every flag its colour (red / yellow / info) from one fixed table |
| | Decides the verdict and the recommended action |

The AI never decides the verdict. It cannot raise a red flag on its own. The one exception, explained in section 4, needs an exact quote from the letter.

### Time and cost per letter

| Letter type | Typical time | Typical cost |
|---|---|---|
| Normal PDF with text | about 25–45 seconds | about $0.035–0.05 (₹3–4.5) |
| Scan or phone photo | about 45–70 seconds | the above plus one OCR call, roughly $0.02–0.04 more |
| Same file uploaded again the same day | instant | free |

**These figures are estimates.** They are based on today's measurements with the previous model, adjusted for Sonnet 5.5's prices and token counting. Sonnet 5.5 has not yet processed enough real letters to give firm averages. The server log now records the real time and cost of every letter, so these numbers can be confirmed.

---

## 2. Reading the letter

### Three kinds of PDF

| Kind | How it is read | What changes |
|---|---|---|
| **Text PDF** (made in Word or by an HR system) | The text is taken straight from the file, word for word. | Highest confidence. Font, metadata and structure checks all work. |
| **Scan** (from a copier, no text inside) | The AI looks at each page image and types out the text (OCR, up to 10 pages). | A yellow flag "Scanned copy – lower confidence". Font changes and editing traces can't be seen. |
| **Phone photo** (e.g. a scanner app) | Same as a scan. A file whose only text is the scanner app's stamp (e.g. "Scanned with …") is treated as having no text. | Same yellow flag, worded "Phone-photo scan". **Every** amount read from it is marked "not confirmed" (see section 6). |

### What the AI sees

- **The text:** the full letter text, up to 60,000 characters.
- **Text PDFs:** page images at reduced resolution, because the words are already in the text. Every page if there are 4 or fewer; otherwise page 1, the salary page, the two best signature pages and the last page.
- **Scans and photos:** every page at normal resolution if there are 4 pages or fewer. For 5 or more pages: page 1, page 2, the salary page and the signature page (at most 5).
- **Always:** one zoomed-in close-up of the signature area. This is the lower part of the last page that has a sign-off, such as "Yours sincerely" or "Authorised Signatory".
- **Labels:** each image is labelled "Page 3 of 5" and so on, and the AI is told the real page count, so it can't misreport how many pages the letter has.

### What is pulled out, and how it's checked against the letter

| Detail | How it is checked |
|---|---|
| Company name, address, CIN/GST, website/email domain | A free-mail domain (gmail, yahoo …) is never accepted as the company's domain. If the AI finds no domain, the checker uses a domain printed in the letter (e.g. in a policy link) whose name matches the company's first word. |
| Candidate name | Re-read by a fixed rule from the letter text, in every place it appears (see "Two different names" in section 4). |
| Role, department, reporting manager, work location | Taken as printed. Shown in the report. |
| HR signatory name and designation | Taken as printed. Used for the HR pillar and the completeness check. |
| Offer date | Must be the letter's **own** issue date (its "Date:" line), never the joining or effective date. If the letter prints no issue date, it is left empty. *This is an instruction to the AI; no rule can verify it, because the joining date is also printed in the letter.* |
| Joining date, contract end date | Taken as printed. Used by the date rules (section 7). |
| Employment type | One of: Permanent, Fixed-Term, Trainee, Intern, Part-Time, Consultant, Not stated. The AI must quote the exact phrase it relied on, and the rule checks that phrase is in the letter. No real quote means "Not stated". |
| Every salary amount | Copied exactly as printed, never calculated. On text PDFs, each amount must be found in the PDF's own text, or it is marked "not confirmed" (section 6). |

---

## 3. The 9 score pillars

The score is out of 100. Eight pillars are worth 11 points each and one (Grammar & Terms) is worth 12. Some rules apply to every pillar:

- **The AI's score is clamped.** It can never go below 0 or above the pillar's maximum.
- **An unjudged pillar gets half marks.** If a pillar could not be judged (the AI's reply was unreadable, or the online check hit only network errors), it gets half marks (5.5). A yellow flag "Some visual checks didn't run" then appears. *Known wording quirk: that flag uses the same title even when the online pillar is the one that couldn't run.*
- **The score is background, not the decision.** The verdict comes from the flags (section 5).

### 3.1 Image Tampering (11 points), scored by the AI

- **Measures:** whether the letterhead and logo look genuine and consistent.
- **Looks at:** the letterhead on each page, and whether the logo matches across pages.
- **Full marks:** a consistent letterhead and logo on every page.
- **Loses points:** a logo that changes between pages, or a letterhead that looks pasted.
- **Rule override:** if the fixed rules detect a composite forgery (section 4), the AI must score this pillar 2 or less, even if the page looks fine to the eye.
- **Example:** a clean, consistent letterhead scores 10/11. The same page flagged as a composite scores 2/11.
- **Can't detect:** a perfect copy of a real company's letterhead. Fraudsters can use the real logo.

### 3.2 Signature Tampering (11 points), scored by the AI

- **Measures:** whether the signature looks credible.
- **Looks at:** the signature close-up and the sign-off area.
- **Normal, no penalty:** a scanned, pasted or digital signature, or a typed name with no signature. A typed-only sign-off may not score below 7.
- **Loses points:** no signature where one is expected, or a visibly manipulated signature.
- **Example:** a typed "For Company X, HR Manager" with no ink scores about 7–9. A signature cut off mid-stroke and overlapping printed text scores low.
- **Can't detect:** whether the person really signed. Section 8 covers embedded digital signatures.

### 3.3 Text Tampering (11 points), scored by the AI with forensic facts from the rules

- **Measures:** signs that text was edited after the letter was made.
- **Looks at:**
  - fonts or baselines that change inside a line;
  - copy-paste seams around the name, salary or dates;
  - sentences broken mid-clause;
  - text that tries to give the checker instructions;
  - the file facts it is given (editor used, floating dates).
- **Not penalised:**
  - a PDF "Author" with a person's or vendor's name;
  - a file modified long after it was created (an old template re-saved);
  - all filled-in values sharing one font that differs from the template body. That's normal template filling. Only a single field that differs from the *other* filled-in fields counts.
- **Example:** a salary figure in a different font from the other filled-in fields loses points. All fields typed in the same different font do not.
- **Can't detect:** edits on a scan or photo. The image has no fonts to compare.

### 3.4 Date Tampering (11 points), scored by the AI; the hard date rules are separate (section 7)

- **Measures:** whether the dates in the letter make sense together, in the body and the annexures.
- **Loses points:** joining before the offer, a future-dated offer, or mixed date formats in one letter (e.g. "12.04.2026" and "4/15/2026").
- **Normal:** a same-day offer and joining (common for walk-in, campus and trainee hiring).
- **Can't detect:** a date that is wrong but plausible, e.g. a changed joining date that still makes sense.

### 3.5 Salary Details (11 points), scored by the AI; the arithmetic is done by rules (section 6)

- **Measures:** how clearly pay is stated: is there a breakdown, a period (monthly/annual) and a CTC?
- **The AI does not check sums.** The fixed salary checks do that, and report it as flags and an info row.
- **Example:** a full monthly and annual table with a CTC line scores high. A single "CTC Rs 3.5 LPA" with no breakdown scores lower, but this is normal for small firms and is not penalised heavily.
- **Can't detect:** whether the salary matches the market or the company's real pay scale.

### 3.6 Grammar & Terms (12 points), scored by the AI

- **Measures:** fluent language and real employment terms: probation, notice, confidentiality, leave, termination, working hours, governing law.
- **Loses points:** missing terms or spelling errors (e.g. "BENIFTS"). These are treated as **quality** gaps, never as proof of a scam.
- **Example:** a full terms section with two typos scores about 9–10/12.
- **Can't detect:** a fraudster who copied a real company's terms word for word.

### 3.7 HR / Signature Details (11 points), scored by the AI

- **Measures:** how complete the sign-off is.
- **Best:** a named signatory with a designation, e.g. "HR Head".
- **Valid:** "Authorised Signatory".
- **Bonus:** an employee code or ID in the annexure, which suggests a real HR system made the letter.
- **Lowest:** no name, or no sign-off at all.
- **Can't detect:** whether that person really works at the company.

### 3.8 Company Details (11 points), scored by the AI

- **Measures:** whether the company's identity is consistent.
- **Format checks:**
  - a CIN must look like `U12345MH2005PTC000000` (a letter, 5 digits, a state code, a year, a category, 6 digits);
  - a GST number must be 15 characters.
- **Normal:** a CIN registered in one state and an office in another. A small firm with no CIN or GST loses only a little.
- **Loses points:** the letterhead, sign-off, stamp or email domain naming different companies, or a malformed CIN/GST.
- **Can't detect:** whether the CIN really belongs to this company. The government register is not queried.

### 3.9 Online Presence (11 points), scored by fixed rules only, never by the AI

The points come from real internet lookups. The pillar has two parts.

**Part A: does the letter's domain exist? (4 points)**
- The checker takes the company domain from the letter: the website or email domain the AI read, or the matching domain printed in the letter (see section 2).
- It looks up that domain's internet address record (DNS "A" record). If the domain exists, the letter earns **4 points**.
- *Example:* a letter on `examplegroup.com` earns 4 if that domain is registered and points somewhere.

**Part B: can the company be found online? (7 points)**

The checker tries three ways, in order, and stops at the first that succeeds:

| Way | What counts | What doesn't count |
|---|---|---|
| **1. The letter's website** | The site answers, shows at least 2,000 characters of real text, **and that text names this company** (the short name is enough when it is also the domain, e.g. infinx.com for "Infinx Technology Solutions") | A tiny holding page (e.g. a 1 KB page); a parent group's global site that never names this subsidiary |
| **2. Wikipedia** | An article whose title matches the company name exactly (ignoring "Pvt", "Ltd", "India" etc.), or the company's short name with a matching official website (VFS Global, vfsglobal.com, for "VFS Global Services Private Limited") | A partial or similar title |
| **Wikidata** | A known company whose official website is the letter's own web address, or carries this company's name | A company with a different name and website |
| **3. A web search (DuckDuckGo)** | The company's full name appears in the results, with at least two results | *This is the weakest of the three: it shows the name exists online, not that the letter is genuine.* |

- **Guessed domains don't count.** If the letter prints no website, the checker tries likely ones (company name + ".com", ".in" …). One that names the company is shown as "Possible company website found", but **never** earns points.
- **Total:** at most 4 + 7 = 11.
- **If every lookup fails because of network errors,** the pillar gets half marks (5.5) and is marked unverified. That is not counted as "not found", and no "domain does not exist" flag is raised.
- **A domain that does not exist** costs the 4 points above. On top of that, if the letter's own email address uses it, a **red** flag is raised (section 4), because no real company sends mail from a domain that does not exist. If it only appears as a website, or next to a correctly spelled version, it is a **yellow** flag (a likely typo).
- **If the company is genuinely not found,** a *yellow* flag "Company not found online" is raised, so the letter goes to MANUAL REVIEW, even if its web address exists. Genuine small companies need a person to confirm them.

**Why the letter's own website is never trusted alone:** a fraudster can register a look-alike domain (e.g. `examplegroup-careers.com`) and put up a page. That is why:
- the website must actually name the company to earn points; and
- the checker separately finds the **official** website on its own and compares it with the letter.

**The contact cross-check (affects flags, not points):**
1. **Find the official site independently.**
   - First choice: Wikidata, the public database behind Wikipedia, which lists "official website" for many organisations. The entry's name must match the company, or be its parent brand, e.g. "Example Group" for "Example Group India Pvt Ltd".
   - Otherwise, the first search result that isn't a directory or social site (LinkedIn, job portals and company-registry sites are skipped), and whose name is part of the company's name.
2. **Compare three things with that site:**
   - **The domain:** the letter's domain must be the same brand as the official one. `examplegroup.co.in` and `examplegroup.com` count as the same.
   - **The phone number:** the last 8 digits of the letter's company phone must appear on the official site's home or contact pages.
   - **The PIN code:** the 6-digit PIN code of the company address in the letter must appear on those pages.
3. **Results:**

| Result | Colour |
|---|---|
| Domain differs from the official one | yellow "Not the company's official web address" |
| Phone or PIN code not on the official site | yellow "Contact details not on the company's site" |
| Phone/PIN code found | info "Letter's contact details match the official site" |
| Official site couldn't be loaded | info "Official site could not be fetched" (never treated as a negative) |

The letter's phone number and address are compared on our own server; they are never sent anywhere. Only the company's name goes to Wikidata, Wikipedia and DuckDuckGo.

**Can't detect:** a genuine small company with no website or listing. It simply gets fewer points and an info note.

---

## 4. Flags

### What the colours mean

| Colour | Meaning | Effect on the verdict |
|---|---|---|
| **Red** | Hard evidence of fraud, found by fixed rules | Any red flag → **SUSPICIOUS** |
| **Yellow** | A person must check this before acting | Any yellow (and no red) → **MANUAL REVIEW** |
| **Info** | Useful to know; not a problem by itself | None |

**Red is reserved for hard evidence found by rules.** The AI can never raise a red flag, with one exception: "Asks for money or bank details" turns red only when the AI quotes a sentence of at least 20 characters that really appears in the letter. Otherwise it stays yellow.

**Each flag appears at most once,** and flags show real values (dates, days, amounts, names). If the AI reports something a fixed rule already owns (e.g. letter age), the rule's version wins and the AI's copy is dropped.

### Red flags

| Flag | Triggered when | Example | Why it matters | Raised by |
|---|---|---|---|---|
| Page built from pasted layers | A page has no text layer, a full-page background image, at least one small pasted image (signature or stamp), heavy vector drawing, and no fonts | "page 1: composited document – overlaid text + 2 pasted images on a background letterhead" | Genuine letters are never built this way; text is drawn over a blank letterhead | Rules |
| Signs of editing, then re-saved online | An online PDF editor was used **and** a date sits alone on a line in the body | "iLovePDF footprint together with page 1: floating date 'April 2026.'" | Content was changed and re-saved, which also wipes the original details | Rules |
| Wording common in job scams | A phrase from a fixed scam list appears, e.g. "processing fee", "security deposit", "do not contact HR", "valid for 24 hours" | "registration fee, kindly deposit" | Genuine employers don't charge fees or forbid you from checking | Rules |
| Blanks never filled in | Blanks like "[Candidate Name]" or "[Salary]" are still in the text | "[candidate name], [date]" | Typical of mass-produced fake letters | Rules |
| Joining date long before offer date | The joining date is more than 90 days before the letter's date. Up to 90 days is only a **yellow** flag, because HR often issues the letter after the person has joined | "Joining date is 366 day(s) before the letter's date." | Suggests a changed date or a reused letter | Rules |
| Letter is dated in the future | The offer date is after today | "Offer dated 20 days after 2026-11-23" | Impossible | Rules |
| Changed after it was digitally signed | An embedded digital signature's fingerprint no longer matches the file | "content changed after signing" | Proof the signed document was changed | Rules |
| Email address doesn't exist | The letter's **own email address** uses a domain that does not exist on the internet, **and** the letter does not also print a near-identical, correctly spelled domain (that case is treated as a typo and stays yellow) | "The letter's own email address uses examplejobs.in, and that domain does not exist" | A real company's email domain always exists; nobody could ever have received mail at that address | Rules |
| Candidate asked to pay or share bank details (quoted) | The AI quotes a real sentence asking for money or bank/OTP details | "'please deposit Rs 5,000 as a refundable security amount'" | The classic offer-letter scam | AI + rule check of the quote |

### Yellow flags

| Flag | Triggered when | Example | Why it matters | Raised by |
|---|---|---|---|---|
| Offer age: N days | More than 180 days since the offer date (or the joining date, if no offer date is printed) | "Offer age: 245 days, counted from the joining date 2026-03-23" | Old letters are sometimes reused or altered | Rules |
| The contract has already ended | The contract end date is before today | "Contract end date 2025-12-31 is before 2026-11-23" | The job in the letter is over | Rules |
| Two different names | Two places in the letter name the candidate with **no name in common**. The places compared are the address block, "Dear …", the declaration ("I, … hereby accept"), an "Employee Name:" field, and an e-sign line. HR, manager and company names are ignored. | 'The address block names "A KUMARI", but the greeting names "B SHARMA"' | A copy-paste error or an edited letter | Rules (if the AI notices it on its own, it's only an info note) |
| Scanned copy – lower confidence | The file has no real text layer | "Phone-photo scan (scanner app) – text was read by OCR" | Tampering checks are weaker on images | Rules |
| Amount read from handwriting/photo – verify against the image | An amount is handwritten, or comes from a phone photo | "1 amount(s) read from handwriting or a phone photo" | Handwriting is easy to misread | Rules |
| Salary checks (one flag per failed check) | A salary sum doesn't work out (section 6) | "monthly gross – deductions = 32,000, printed net 33,000" | The figures contradict each other | Rules |
| Re-printed copy, not the original | Made by a "print to PDF" program | "Produced by 'Microsoft: Print To PDF'" | A copy hides the original's details | Rules |
| A date may have been edited | A date sits alone on a line in the middle of the page | "page 1: floating date '23 March 2026'" | A common trace of an edited date | Rules |
| Went through an online PDF editor | Made or changed with iLovePDF, Smallpdf, PDF24, PDFescape, PDFsam or Sejda | "PDF processed with Smallpdf" | Worth asking for the original | Rules |
| Made with design software | Made with Canva, Photoshop, GIMP, Illustrator, CorelDraw, Inkscape, Affinity, Foxit editor or WPS | "Created/edited with 'Canva'" | HR systems don't make letters in design tools | Rules |
| File date is in the future | The file's creation date is after today | "creation date 2027-01-10 is in the future" | The clock or the file was altered | Rules |
| File says it is a sample | The file's own title, subject or keywords contain "specimen", "sample", "dummy", "void", "not valid" or "not a real …". ("Template" is **not** on the list: genuine HR letters often keep a Word template title.) | "The PDF's own title/subject/keywords contain 'SPECIMEN'" | It was saved as a sample, not issued to a candidate; ask for the original letter | Rules |
| Web address not found | The letter's domain doesn't exist, but only as a website mention, or next to a correctly spelled version (a likely typo, e.g. "comapnies" beside "companies"). If the letter's own email uses the dead domain, the red flag above is raised instead. A network error or DNS timeout raises **no** domain flag. | "examplejobs.in – domain does not exist (NXDOMAIN)" | The website or contact may be wrong; check it | Rules |
| Letter's domain is not the official domain | Cross-check (section 3.9) | "Letter uses example-careers.com; official site is example.com" | Look-alike domains are a common scam | Rules |
| Contact details not on the company's site | Cross-check (section 3.9) | "Not found on example.com: phone number" | Use the official contact instead | Rules |
| Added to after it was digitally signed | Bytes were added after the last digital signature | "Bytes were added after the last signature" | Something changed after signing | Rules |
| Job type doesn't match the terms | Read as Permanent, but a contract end date is printed | "Read as Permanent, but a contract end date 2026-12-31 is stated" | The terms don't match the type | Rules |
| Important details missing | Fewer than 60% of 10 key items are present: company name, address, candidate, role, HR designation, offer date, joining date, salary, logo, signature | "Document only 50% complete – missing: joining date, salary" | Real letters carry these | Rules |
| Company not found online | No lookup could confirm the company, even if its web address exists | "No online presence for 'Example Traders' – tried: Wikipedia, DuckDuckGo" | A made-up company can't be found either | Rules |
| No company signatory found | The letter gives no HR name or designation and has no digital signature | "The letter names nobody who signed it for the company" | A genuine offer is issued by someone | Rules |
| Score below 80 | The pillar total is between 51 and 79 | "Pillar total 72/100" | Only a letter scoring 80 or more can be LEGITIMATE | Rules |
| Score below 51 | The pillar total is under 51 | "Pillar total 46/100" | Many quality signals are weak at once | Rules |
| Some visual checks didn't run | A pillar couldn't be judged (see section 3) | "Could not run: some checks" | Part of the letter wasn't assessed | Rules |
| The check didn't finish | The AI's reply couldn't be read, the AI declined, or the reply was cut off | "AI scoring incomplete: the model declined …" | The scores are fallbacks | Rules |
| Part of the file couldn't be read | Part of the file couldn't be processed, or blank-looking text such as "______" was found in the letter. Formatting is ignored: acceptance lines like "Signature: ______ Date: ______", e-mail "Forwarded message" headers, separator lines and dash leaders in salary tables ("Gratuity-----(C)"). Real template text such as "[CANDIDATE NAME]", "&lt;DISPLAY_NAME&gt;", "{{date}}" or "RRRRRR" is always counted. | "Placeholder scan: 1 pattern type(s) found across 1 page(s)" | Re-upload a clean copy, or check the blank is meant to be there | Rules |
| Salary looks wrong | A figure can't be right for its period | "Annual CTC stated as Rs 12,000 – a monthly-sized amount" | Likely a typo or a misread | AI |
| Text may have been edited | One filled-in field looks different from the others | "Joining date in a different font from the other filled-in fields" | A single field may have been changed | AI |
| Signature or stamp looks pasted | Hard edges, a box behind it, a resolution mismatch | "Stamp has a white box behind it" | It may have been added later | AI |
| More than one company named | The letterhead, stamp, sign-off or email name different companies | "Stamp names a different company" | Who is the real employer? | AI |
| Contact details look suspicious | HR uses free mail, or a look-alike of the company domain | "HR email is on gmail.com" | Impersonation risk | AI |
| Dates don't match | Dates inside the letter disagree. Signing before the joining date is **normal** and is not flagged. | "Annexure says joining 1 May, body says 15 May" | One of them is wrong | AI |
| Candidate asked to pay or share bank details (not quoted) | As the red version, but without a verifiable quote | "Letter mentions a refundable deposit" | Check the wording yourself | AI |

### Info rows (shown, never change the verdict)

| Info row | When | Example |
|---|---|---|
| Salary checks: N of M passed | The salary arithmetic could be checked | "Salary checks: 7 of 7 passed" (a detail line appears only if a check failed or wasn't confirmed) |
| Digital signature is intact | A real digital signature covers the whole file and matches it | "Signed by '…'; covers the whole file; content unchanged since signing; self-issued certificate" |
| E-sign shown as image only – not verifiable | The page shows an e-sign box, but nothing is embedded in the file | "Digital-signature box on page 4; no signature embedded" |
| Letter's contact details match the official site | Cross-check found the phone or PIN code | "Found on example.com: phone number, address PIN code" |
| Official site could not be fetched | Cross-check couldn't load the site | — |
| File made after the joining date | The file was created after the joining date. Info only: about 2 in 3 saved letters with readable dates do this | "PDF created 2026-04-06, 14 days after the joining date" |
| PDF is older than the offer date | The PDF is dated more than 30 days before the offer. Info only, because HR software that fills an old template does this | "PDF dated 2026-01-06, 311 days before the offer date" |
| File changed after it was made | Modified more than a day after created; usually an old template re-saved | "Modified 488 days after creation" |
| File details are missing | No author, date or program in the file details | — |
| File has no date | The file has an author or program but no creation or modification date, so its age and edit history can't be checked. An info row only: about 1 in 8 genuine letters (CamScanner and other scanner apps, Oracle and HTML-to-PDF HR systems) have no dates. | "The PDF has no creation or modification date (made with 'intsig.com pdf producer')" |
| Joining very soon after the offer | Joining 0–2 days after the offer | "Only 1 day(s) gap" |
| No mail server on domain | The domain has no email server of its own | — |
| Employment type not stated in the letter | The AI's choice had no real quote behind it | "Model said 'Permanent' but its evidence is not in the letter text" |
| Salary amount could not be read / Transcribed amount not found in PDF text | An amount couldn't be parsed, or the AI mis-copied it | — |
| Note | Anything else the AI found worth a glance (notes about metadata, age or dates are dropped, because rules own those) | — |

---

## 5. How the final verdict is decided

### The rules

| Flags on the letter | Verdict | Recommended action |
|---|---|---|
| At least one **red** | **SUSPICIOUS** | REJECT |
| No red, at least one **yellow** | **MANUAL REVIEW** | REVIEW |
| No red, no yellow (info rows are fine) | **LEGITIMATE** | APPROVE |

Nothing else decides the label. The score counts only through the "Score below 80" and "Score below 51" flags.

### How the score relates to the verdict

- The score is the sum of the 9 pillars, out of 100.
- A pillar total **under 51** raises the yellow flag "Score below 51", so such a letter is at least MANUAL REVIEW.
- A total of **51–79** raises the yellow flag "Score below 80", so **LEGITIMATE always means 80 or more**.
- **The displayed score is capped to match the label,** so the number never contradicts the verdict:
  - MANUAL REVIEW is shown as at most **79**;
  - SUSPICIOUS is shown as at most **50**.

  For example, a letter whose pillars add up to 86 but has one yellow flag shows **79/100 – MANUAL REVIEW**.

### Worked examples

**A. Clean letter.** A text PDF dated 20 days ago, all salary checks pass, and the domain exists and matches the official site.
- Pillars add up to 88. There are no red or yellow flags.
- Info rows: "Salary checks: 7 of 7 passed" and "Letter's contact details match the official site".
- **Result: LEGITIMATE, APPROVE, 88/100.**

**B. Scam letter.** The text contains "kindly deposit Rs 4,500 as a refundable security amount".
- Red flag "Wording common in job scams" (the rules found "kindly deposit" and "refundable deposit").
- The AI also reports "Candidate asked to pay" with the exact sentence. The quote is found in the letter, so that flag is red too.
- Pillars add up to 71, shown as **50**.
- **Result: SUSPICIOUS, REJECT, 50/100.**

**C. Old but genuine letter.** Offer dated 265 days ago, scanned on a copier, salary checks all pass.
- Yellow flags: "Offer age: 265 days" and "Scanned copy – lower confidence".
- Pillars add up to 85, shown as **79**.
- **Result: MANUAL REVIEW, REVIEW, 79/100.**

---

## 6. The salary checks

### How it works

1. **The AI copies, never calculates.** It copies every printed amount into a table: label, section, category (earning, deduction, employer contribution, benefit, variable pay, gross total, deduction total, net, CTC, other subtotal), period (monthly, annual, hourly, one-time) and the amount **exactly as printed**.
2. **The rules read each amount:**
   - "17,139" → 17,139;
   - "Rs. 4,63,920/-" → 463,920;
   - "2.05 L" or "2.05 LPA" → 205,000;
   - "12K" → 12,000;
   - "1.2 Cr" → 1,20,00,000;
   - "Nil" → 0;
   - "NA" or "–" → **no amount** (not zero).
3. **The rules do the arithmetic.**

### Example salary structure (made-up numbers)

| | Monthly | Annual |
|---|---|---|
| Basic | 18,000 | 2,16,000 |
| HRA | 7,200 | 86,400 |
| Special allowance | 9,800 | 1,17,600 |
| **Gross (A)** | **35,000** | **4,20,000** |
| PF (employee) | 2,160 | 25,920 |
| Professional tax | 200 | 2,400 |
| **Total deductions (B)** | **2,360** | **28,320** |
| **Net take-home (A – B)** | **32,640** | **3,91,680** |
| Employer PF (C) | 2,160 | 25,920 |
| Insurance (D) | 1,500 | 18,000 |
| **CTC fixed (A + C + D)** | **38,660** | **4,63,920** |
| Variable pay | – | 46,392 |
| **CTC incl. variable** | | **5,10,312** |

### The seven checks

| Check | In plain words | With the numbers above |
|---|---|---|
| **C1 Readable** | Every amount can be read as a number | All amounts read → pass |
| **C2 Monthly × 12** | For each line printed both monthly and annually, annual = 12 × monthly | Basic 18,000 × 12 = 2,16,000 ✓. Variable pay is shown only annually → skipped, not failed |
| **C3 Earnings = gross** | The earnings add up to the printed gross | 18,000 + 7,200 + 9,800 = 35,000 ✓ |
| **C4 Deductions = total** | The deductions add up to the printed total deductions | 2,160 + 200 = 2,360 ✓ |
| **C5 Net** | Gross minus deductions = the printed net | 35,000 − 2,360 = 32,640 ✓ |
| **C6 CTC** | Gross + employer contributions + benefits = the printed CTC (with variable pay added, if the CTC includes it) | 35,000 + 2,160 + 1,500 = 38,660 ✓; 4,63,920 + 46,392 = 5,10,312 ✓ |
| **C7 Letter vs table** | A CTC written in the letter's sentences matches the CTC in the table | "Your annual CTC is Rs 5,10,312" = table ✓ |

**If the net were printed as 33,640:** C5 fails, and a yellow flag appears: "Gross minus deductions is not the net pay – monthly gross − deductions = 32,640, printed net 33,640".

- **Results:** each check is *pass*, *fail*, *skip* (not enough figures printed to check) or *not confirmed*.
- **The info row:** "Salary checks: N of M passed" appears when at least one real arithmetic check (C2–C7) ran. It adds a detail line only when something failed or wasn't confirmed.
- **Rounding tolerance:** a sum may be off by ₹1 per amount added, or 0.2% of the total, whichever is larger. For monthly × 12, ₹12 or 0.2%. Rounding never triggers a flag.
- **Subtotals:** if the table labels "Sub Total (A)" generically, it is treated as the gross only when it is the only subtotal in the earnings section. Otherwise the check is skipped rather than guessed.

### Periods, formulas and handwriting

- **Monthly, annual, hourly:** each period is checked separately. Hourly letters work the same way. For example: gross 71.06 per hour, minus PF 8.53 and ESI 0.53, equals net 62.00.
- **Formula rows:** a row that is a rule rather than an amount, such as "12% of applicable PF wage", "As applicable" or "if applicable", is kept aside. It is never counted as missing or wrong.
- **"Not confirmed":** an amount is never treated as verified when:
  - it is **handwritten** (the AI marks it); or
  - it comes from a **phone photo** (every amount); or
  - on a text PDF, the AI's copy of it **can't be found in the file's own text**, i.e. the AI mis-copied it.

  Any check that uses such an amount is *not confirmed*, never *passed* or *failed*.
- **"Verify against image":** for handwritten or photo amounts, a yellow flag tells the reader to look at the original themselves. This exists because handwriting is genuinely unreliable: in testing, one handwritten "14,000" was read as 1,44,000 twice and as 12,000 once.

### Deliberately NOT treated as a problem

The AI is told explicitly that none of these are findings:
- no PF line (PF isn't compulsory above the ₹15,000 wage ceiling, or for small firms);
- employer PF at or above ₹1,800;
- zero gratuity "as per the Act";
- low or zero HRA;
- no net or CTC line;
- a single CTC figure with no breakdown;
- missing CIN or GST.

---

## 7. Date checks

| Check | Rule | Colour |
|---|---|---|
| **Offer age** | More than 180 days (about 6 months) since the offer date | Yellow, e.g. "Offer age: 235 days" |
| **No offer date printed** | The age is counted from the joining/effective date instead, and the flag says so | Yellow |
| **Neither date printed** | No age check | — |
| **Future offer** | The offer date is after today | Red |
| **Joining before offer** | Impossible | Red |
| **Very short gap** | Joining 0–2 days after the offer | Info (common for walk-in or trainee hiring) |
| **Long gap** | Joining more than 90 days after the offer | Recorded, but not flagged |
| **Contract ended** | A fixed-term end date before today | Yellow |
| **PDF created after joining** | The file's creation date is after the joining date | Info only, and only for files made in Word or an HR system |
| **Old template dates** | The file was modified long after it was created (a reused template) | Info only; the AI is told not to deduct for it |
| **File creation date in the future** | More than a day ahead of today | Yellow |

"PDF created after joining" is never applied to scans, phone photos, scanner-app files or re-prints. Those files are naturally made later, whenever someone scans or re-prints the letter, so their dates say nothing about when HR made it.

---

## 8. Signatures

| Kind | What the checker does | What it proves |
|---|---|---|
| **Ink signature** (scanned or pasted as an image) | The AI judges whether it looks credible (Signature pillar) | Only that nothing looks visibly wrong. It can't prove who signed. |
| **Typed name, no signature** | Normal for soft-copy letters; not scored below 7 | — |
| **Embedded digital signature** (a real e-sign inside the file) | The rules check that the signature covers the **whole** file, and that the file's fingerprint still matches what was signed. They also read the signer's certificate name. | **Intact** = the file hasn't changed since it was signed. |
| **E-sign stamp that is only a picture** | The AI notices a "Digitally signed by …" box; the rules find nothing embedded | Nothing; it can't be verified (info row) |

**What "intact" does not prove:**
- **Who signed.** Many e-sign certificates are *self-issued*, meaning the signer created them, so the name on them is not independently confirmed. The report says so.
- **Whether the certificate is trusted.** The checker confirms the content is unchanged; it does not run a full trust check on the certificate chain.

| Signature check result | Colour |
|---|---|
| Fingerprint doesn't match (content changed after signing) | **Red** |
| Bytes added after the last signature | **Yellow** |
| Intact | **Info** |

---

## 9. Limits: what the checker cannot do

- **It can't prove who signed** a letter, or that a named HR person exists.
- **It can't see edits on a scan or photo.** Without a text layer there are no fonts, layers or edit traces to inspect.
- **It can't verify small companies with no website or listing.** They simply get fewer online points and an info note.
- **It can't read handwriting reliably.** That's why handwritten amounts are never treated as confirmed.
- **It can't call HR or the company,** and it doesn't query the government company register (MCA21) or the GST portal.
- **It can't catch a perfect copy** of a real company's letter that changes only the candidate's name and believable details.
- **Some scam phrases can appear in genuine letters.** The fixed scam-phrase list includes generic phrases such as "security deposit" and "keep this offer confidential". A genuine letter that asks for a bank account number for salary credit would be flagged red. *How often this happens on genuine letters has not been measured.*
- **The web-search part of the online check is weak.** It shows the company's name exists online, not that the letter is genuine.
- **The offer date relies on the AI.** No rule can confirm that the date the AI took is the letter's own issue date.
- **The AI can make reading mistakes.** That's why its amounts and quotes are checked against the letter where possible, and why it can't raise red flags on its own.
- **Only the first 60,000 characters of text are read by the AI.** Only 1 of the 418 saved letters is longer than that.

---

## 10. Worked examples (anonymised)

These four letters were run through the current checks during testing. Names, phone numbers and addresses are left out. Ages are as of the day of testing.

### Example 1: a genuine scanned letter

- **Letter:** a 2-page offer from a non-profit foundation, scanned on a copier, with no text layer.
- **Read:** OCR transcribed both pages. The AI read:
  - a full salary annexure, monthly and annual, with sections for earnings, deductions, benefits and retirals, plus variable pay;
  - a CTC of about Rs 5 lakh a year;
  - offer date and joining date 13 days apart;
  - employment type **Permanent**, quoted from "probation … confirmation of your services".
- **Checks:**
  - Salary: all 7 checks passed (earnings minus deductions matched the printed net, and the components matched the printed CTC).
  - Dates: consistent.
  - Online: the foundation's domain exists; Wikidata lists the same domain as its official site; the letter's phone number and PIN code were both found on that site.
- **Flags:**
  - yellow "Offer age: 265 days" (offer dated about 9 months earlier);
  - yellow "Scanned copy – lower confidence";
  - info "Salary checks: 7 of 7 passed" and "Letter's contact details match the official site".
- **Verdict: MANUAL REVIEW, 79/100** (pillars about 83–85, capped). The letter itself looks genuine. It is held only because it's old and is a scan.

### Example 2: an expired fixed-term contract

- **Letter:** a 5-page fixed-term appointment from a facilities-services company, Word text layer, signed with an embedded e-signature by the employee.
- **Read:**
  - employment type **Fixed-Term**, quoted from "appointment shall be for a fixed term";
  - joining date in May of the previous year; contract end date 31 December of the previous year; **no offer date printed**;
  - monthly basic + DA + HRA = gross;
  - no CTC or net printed; deductions written as formulas ("12% of applicable PF wage").
- **Checks:**
  - Salary: earnings = gross ✓; the other checks were skipped, because no CTC or net is printed. The formula rows are not counted as missing.
  - Dates: age counted from the joining date (567 days); the contract end date is in the past.
  - Signature: the embedded signature covers the whole file and is unchanged; the certificate is self-issued.
- **Flags:**
  - yellow "Offer age: 567 days" (counted from the joining date);
  - yellow "The contract has already ended";
  - info "Digital signature is intact"; info "File changed after it was made" (an old template, not penalised).
- **Verdict: MANUAL REVIEW, 79/100.** The letter is probably genuine, but the job it describes is over. Ask whether the contract was extended.

### Example 3: addressee and greeting names differ

- **Letter:** a 5-page fixed-term letter from the same company, Word text layer, no embedded signature.
- **Read:** the address block at the top names one person, but the greeting "Dear …" and the body name a different person. No offer date is printed.
- **Checks:**
  - Name check: the address block and the greeting share no name, so it fires.
  - Dates: age counted from the joining date (245 days). The PDF was created 14 days after the joining date.
- **Flags:**
  - yellow "Two different names": 'The address block names "…", but the greeting names "…"';
  - info "File made after the joining date";
  - yellow "Offer age: 245 days".
- **Verdict: MANUAL REVIEW, 79/100.** The text matched another letter from the same company almost word for word. It looks built by editing that letter: either an HR copy-paste error or a forgery. Both need a call to HR.

### Example 4: a phone photo with a handwritten CTC

- **Letter:** a 1-page "expression of interest" form photographed with a scanner app. The candidate's name, dates and annual CTC are handwritten in the blanks.
- **Read:**
  - the file's only text was the scanner app's stamp, so it was treated as a photo and transcribed by OCR;
  - the AI read the handwritten annual CTC as 12,000. The true figure is 14,000; in other runs it was read as 1,44,000;
  - offer date and joining date 4 days apart;
  - GST number printed; no website.
- **Checks:**
  - Salary: the CTC is marked **not confirmed** (handwriting on a photo), so no salary check can pass or fail.
  - Online: no domain; not found online.
- **Flags:**
  - yellow "Scanned copy – lower confidence (phone-photo scan)";
  - yellow "Amount read from handwriting/photo – verify against the image";
  - yellow "Salary looks wrong" (an annual CTC of about 12,000 is a monthly-sized amount);
  - yellow "Offer age: 235 days";
  - yellow "Company not found online";
  - the handwritten blanks are **not** flagged as edits, because handwriting in the blanks of a printed form is normal.
- **Verdict: MANUAL REVIEW, about 53–64/100.** Read the CTC on the original and ask HR whether it is monthly or annual.

---

## 11. Glossary

| Term | Meaning |
|---|---|
| **CTC** | Cost to Company: everything the employer spends on you per year (gross pay + employer PF + benefits, sometimes + variable pay) |
| **Gross** | Total earnings before deductions |
| **Net / take-home** | What reaches your bank account: gross minus deductions |
| **Basic** | The core salary component; PF and gratuity are calculated from it |
| **HRA** | House Rent Allowance |
| **DA** | Dearness Allowance |
| **PF / EPF** | Provident Fund: a retirement saving, usually 12% from the employee and 12% from the employer. Compulsory only up to a ₹15,000 wage. |
| **ESI / ESIC** | Employees' State Insurance: health insurance for lower wages (gross up to ₹21,000 a month); 0.75% employee, 3.25% employer |
| **PT** | Professional Tax: a small state tax, e.g. ₹200 a month in some states |
| **Gratuity** | A lump sum paid after 5+ years of service; often shown as "as per the Act" or 0 |
| **Variable pay** | A performance-linked part of CTC, often paid yearly |
| **OCR** | Optical Character Recognition: turning a picture of text into actual text |
| **Text layer** | The real, selectable text inside a PDF. Scans and photos don't have one. |
| **Metadata** | Hidden details stored in a PDF: the program that made it, author, created and modified dates, title |
| **CIN** | Corporate Identity Number: a company's registration number with the Ministry of Corporate Affairs (21 characters) |
| **GST / GSTIN** | Goods and Services Tax registration number (15 characters; the first two digits are the state) |
| **MCA21** | The government's company register, where a CIN can be looked up |
| **Domain** | The name part of a website or email address, e.g. `example.com` |
| **DNS** | The internet's address book. A domain "resolves" if it has an entry, i.e. it exists. |
| **MX record** | A DNS entry saying where a domain's email is delivered |
| **Wikidata** | A free public database of facts behind Wikipedia, including organisations' official websites |
| **E-sign / digital signature** | A cryptographic signature embedded in the PDF file itself (not just a picture of one) |
| **Certificate** | The electronic ID attached to a digital signature. "Self-issued" means the signer created it themselves. |
| **ByteRange** | The part of a PDF file a digital signature covers. If it doesn't reach the end of the file, something was added after signing. |
| **Fingerprint (hash)** | A short code calculated from the file's contents. Any change to the content changes it. |
| **Composite forgery** | A fake made by drawing text and pasting a signature or stamp onto a blank copy of a real letterhead |
| **Re-printed copy** | A PDF made by "printing" another PDF to a new file; it loses the original's details |
| **Floating date** | A date sitting alone on a line in the body, a common trace of an edited date |
| **Pillar** | One of the 9 scored areas that make up the 100-point score |
| **Flag** | A finding shown in the report: red (fraud evidence), yellow (check this) or info (for information) |
