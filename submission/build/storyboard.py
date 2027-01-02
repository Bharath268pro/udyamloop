"""The demo video, scene by scene: what is shown and what is said.

kind "slide": a deck slide (slides/slide-NN.png), full frame.
kind "app": a screenshot (shots/*-NAME.png) in a phone frame, scrolled from top_css to end_css,
with a heading and short points beside it.
All people and figures shown are invented.
"""

SCENES = [
    dict(kind="slide", src=1, say=(
        'This is UdyamiSaathi: a learning companion for women who want to turn a skill or a product into a business. Built for the GHCI 27 Hackathon, Problem Statement 1.')),
    dict(kind="slide", src=2, say=(
        'In India, women-owned small businesses face a credit gap of thirty-five percent, against twenty-four percent for all small businesses, according to SIDBI. Many women with a real skill were never taught the business side, and cannot afford a costly mistake. We give her a safe place to practise the money decisions, with her own numbers.')),
    dict(kind="slide", src=3, say=(
        "UdyamiSaathi follows one loop: assess, understand, recommend, teach, act, measure, and adapt. "
        "One rule holds it together. Generative AI explains and teaches, but ordinary code calculates every amount.")),
    dict(kind="app", src="welcome-en", alt="welcome-hi", head="Hindi or English",
         points=["Large buttons for a basic phone", "Works in any phone browser"], say=(
        "Let's see it working. We follow Sunita, an invented tea stall owner. The very first page "
        "works in Hindi or English, with large buttons, on any phone browser.")),
    dict(kind="app", src="signup", head="Sign up with consent",
         points=["Consent is asked, not assumed", "Demo history is invented and labelled"], say=(
        "She signs up and gives her consent. For this demo she starts with an invented sample history, "
        "and every page says so.")),
    dict(kind="app", src="placement", head="Placement test", top=180, end=1500,
         points=["Where her business is today", "Her product, price, cost and dream", "Six quick money questions"], say=(
        "A short placement test asks where her business is today, what she sells, her price and cost, "
        "what she dreams of, and six quick questions on money and stock.")),
    dict(kind="app", src="level", head="Her level and course",
         points=["Level 2: Intermediate", "14 modules in 3 levels", "Food and textile first"], say=(
        "She is placed at Level 2, Intermediate, and gets a recommended course, "
        "chosen from fourteen modules across three levels.")),
    dict(kind="app", src="dashboard", head="Dashboard", end=700,
         points=["Learning today and streaks", "Her recommended course", "A daily business challenge"], say=(
        "Her dashboard shows her learning today, her streak, her course, and a short daily business challenge.")),
    dict(kind="app", src="lesson", head="Lessons with her product", end=1100,
         points=["Same teaching for everyone", "Examples use Masala chai", "Read aloud on the phone"], say=(
        "Each lesson teaches the same ideas to everyone, but the examples use her own product, Masala chai. "
        "She can have any lesson read aloud by her phone.")),
    dict(kind="app", src="test-result", head="Tests that teach", end=420,
         points=["6 questions about her business", "Code works out every answer", "Wrong answers explained"], say=(
        "The module test asks six questions about her own business, and code works out every right answer. "
        "When she gets an answer wrong, she sees why, and which parts to read again.")),
    dict(kind="app", src="test-pass", head="Pass, then move on",
         points=["5 of 6 right to pass", "Options reshuffle on a new try", "Next module opens"], say=(
        "On a later try she passes, and her next module opens.")),
    dict(kind="app", src="readback", head="Enter the day",
         points=["What she bought, sold and had left", "Read back before saving", "Nothing saved until she says yes"], say=(
        "The app also helps her decide, every day. She types what she bought, sold, and had left. "
        "The app reads it back, and nothing is saved until she says yes.")),
    dict(kind="app", src="saved", head="One costed plan", end=380,
         points=["From comparable past days", "Shows the money at stake", "Refuses under 7 days of records"], say=(
        "Then it gives one costed plan for tomorrow. On her last eleven normal days she bought twenty buns, "
        "and about six were thrown away each day. Buying fourteen would have earned about thirty-eight rupees "
        "a day, instead of about eleven. With fewer than seven days of records, it refuses to guess.")),
    dict(kind="app", src="accepted", head="She decides",
         points=["Yes, a different number, later, or no", "Her choice is recorded", "Later: days after against days before"], say=(
        "She decides: yes, a different number, not tomorrow, or no. Later, the app compares the days "
        "after the plan with comparable days before.")),
    dict(kind="app", src="library", head="Business Library", end=500,
         points=["31 free videos, courses and papers", "Today's wholesale prices", "Always with the market date"], say=(
        "The Business Library adds free videos and courses, and today's wholesale prices for her materials, "
        "always with the market date.")),
    dict(kind="app", src="simulator", head="Simulator",
         points=["Move price, cost and sales", "See weekly earnings change"], say=(
        "A simulator lets her move price, cost and sales, and see what happens to her weekly earnings.")),
    dict(kind="app", src="academy-sim", head="Entrepreneurship Academy", end=500,
         points=["Real, sourced case studies", "A business simulation", "Module 1 of 15 complete"], say=(
        "The Entrepreneurship Academy goes deeper, with real case studies and a business simulation. "
        "Module one of fifteen is complete.")),
    dict(kind="app", src="lesson-hi", alt="dashboard-hi", head="Hindi throughout the course", end=600,
         points=["Course, tests and dashboard", "Hindi drafts await review", "Round 1 said Tamil"], say=(
        "The course also works in Hindi. We switched from Tamil, promised in Round 1, to Hindi and English, "
        "so our team can review every word.")),
    dict(kind="app", src="settings", head="Her data, her choice", top=1290, end=1290,
         points=["Download all her data", "Delete her account and every record"], say=(
        "And her data stays hers: she can download all of it, or delete her account and every record.")),
    dict(kind="slide", src=9, say=(
        'Under the hood: Python and FastAPI, server-rendered pages for any phone browser, SQLite records, and four hundred and forty-nine automated tests, running on AWS Lightsail over HTTPS.')),
    dict(kind="slide", src=10, say=(
        'For generative AI, lesson examples can be rewritten around her vision, in her own language, by Claude Opus 5.5, behind a swappable model interface. Every number in generated text must match a value the code calculated. To be clear, this path is tested with a stand-in model, and has not yet run against the live API.')),
    dict(kind="slide", src=12, say=(
        "Security and privacy are built in: consent, minimum data, no Aadhaar or bank details, hashed passwords, "
        "and she accepts or rejects every plan.")),
    dict(kind="slide", src=13, say=(
        "New sectors and languages are data files, so the course can widen without new code. Next, we will run "
        "a supervised trial with real owners, review the Hindi, and add speech entry.")),
    dict(kind="slide", src=15, say=(
        "UdyamiSaathi. Learn the business with your own numbers, in your own language. Thank you.")),
]
