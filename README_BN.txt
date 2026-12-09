MEDUSA CLOUD STORAGE — Setup

1) নিরাপত্তা:
   আপনার আগের Bot Token চ্যাটে প্রকাশিত হয়েছে। @BotFather থেকে token revoke করে নতুন token নিন।
   নতুন token কখনো GitHub-এ বা ZIP-এর ভিতরে রাখবেন না।

2) Render:
   - ZIP extract করে GitHub repository-তে সব ফাইল upload করুন।
   - Render-এ New + Blueprint নির্বাচন করে render.yaml deploy করুন।
   - Environment-এ BOT_TOKEN নামে নতুন token দিন।
   - Render persistent disk যুক্ত থাকবে; disk না থাকলে deploy/restart-এ local files হারাতে পারে।

3) Website:
   Password: HK-385-HK
   Admin Telegram ID: 8728427543
   Group ID: -1005902960711

4) Telegram:
   Bot-কে গ্রুপে add করুন এবং document পাঠানোর permission দিন।
   BotFather-এ /setprivacy -> bot নির্বাচন -> Disable করুন (group command পড়তে)।
   Group-এ /backup লিখলে ZIP backup তৈরি ও পাঠাবে।
   Backup ZIP message-এ reply দিয়ে /restore লিখলে restore হবে।
   প্রতিদিন ২৪ ঘণ্টা পর ZIP পাঠিয়ে pin করার চেষ্টা করবে।

5) সীমাবদ্ধতা:
   - এই সংস্করণে upload প্রতি ফাইল সর্বোচ্চ 20 MB।
   - Telegram Bot API cloud download সীমার কারণে বড় backup ZIP restore নাও হতে পারে।
   - Telegram-এ backup পাঠানো সফল হলেও Render disk হলো live storage; Telegram backup আলাদা।
   - Render-এ একটিমাত্র instance/worker রাখুন; একাধিক instance হলে bot polling duplicate হতে পারে।
   - ZIP-এ DB ও uploads থাকে। Restore করলে বর্তমান ফাইল তালিকা ও uploads backup অনুযায়ী বদলে যাবে।
