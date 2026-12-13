# Little Lights API

Session cookie auth. Send cookies on every request (`credentials: "include"`). The cookie name is `session_cookie`.

Most routes require a verified account. Catalog writes (skills, steps, games) require an admin.

Errors are `{ "detail": "..." }` with status 400, 401, 403, or 404.

File uploads are multipart form data. Do not send `thumbnail_url`, `video_url`, `image_url`, or `media_url` as input. The API stores the file and returns a usable URL in the response.

Enums accept the name or the number.

| Name | Values |
|---|---|
| Role | `PARENT` 1, `GUARDIAN` 2, `EXTERNAL_ACCESS` 3 |
| Gender | `MALE` 1, `FEMALE` 2, `OTHER` 3 |
| Time of day | `MORNING` 1, `AFTER_DINNER` 2, `BEDTIME` 3 |
| Days | `Mon` `Tue` `Wed` `Thu` `Fri` `Sat` `Sun` |
| Feedback | `REPORT` 1, `COURSE_REQUEST` 2 |
| Game type | `QUIZ` 1, `SPELLING` 2, `DRAWING` 3, `IMAGE_GUESS` 4 |

Access to a child: `owner` (the parent who created the child), `parent` (invited co-parent), `guardian`, `external`. Owners and invited parents can edit. Guardians and external access can view and play. Only the owner can delete a child or revoke an invite.

## Auth `/api/auth`

### `POST /create-user` JSON

`email`, `password`, `confirm_password`, optional `name`, optional `invitation_code`.

Password at least 8 characters and must match. With `invitation_code`, the email must match the invite and the account role becomes the invited role. Otherwise the role is `PARENT`.

`201` `{ detail, user: { id, email, is_verified, role } }`

Also sends a 6-digit email code, valid 10 minutes, and starts the session.

### `POST /verify-email` JSON

`email`, `otp`. `200` `{ message }`.

### `POST /resend-verification` JSON

`email`.

### `POST /login` JSON

`email`, `password`. `200` `{ user: { id, email, is_verified }, profile: { id, name, role }, message }`.

### `POST /logout`

`200` `{ message }`.

### `GET /user/me`

`{ user: { id, email, is_verified, is_active, is_admin, created_at }, profile: { id, name, role, avatar_url, referral_code, total_referrals, is_premium } }`.

### `GET /users?skip=0&limit=20`

Account cards without email. `limit` max 100. `{ users: [{ id, name, role, avatar_url, is_verified }], total, skip, limit }`.

### `GET /user/{user_id}`

Same card plus `email`.

### `PATCH /profile/update` multipart

Optional `name`, optional `avatar_file`. Returns the profile, including `avatar_url`.

### `PATCH /profile/update/user-email` JSON

`email`.

### `POST /change-password` JSON

`current_password`, `new_password`, `confirm_new_password`.

### `POST /request-password-reset` JSON

`email`. Always the same message, whether or not the email exists.

### `POST /reset-password` JSON

`email`, `otp`, `new_password`, `confirm_password`.

### `GET /verification-status`

`{ is_verified, email, message }`.

### `DELETE /delete-user`

`{ detail }`. Deletes the account and the children that account owns.

## Children `/api/child`

Verified account required.

### `POST /` JSON

`name`, optional `gender`, `birth_date` (`YYYY-MM-DD`), `categories` (list of strings), `personalization_questions` (object).

`201` child object: `id`, `profile_id`, `name`, `gender`, `birth_date`, `age`, `points`, `avatar_url`, `categories`, `personalization_questions`, `badges`, `access`.

New children start at 100 points.

### `GET /`

`{ children: [ child object ] }`. Own children plus children shared by an accepted invite.

### `GET /{child_id}`

One child. The owner also receives `invitations`.

### `PATCH /{child_id}` multipart

Owner or invited parent. Optional `name`, `gender`, `birth_date`, `categories` (JSON string), `personalization_questions` (JSON string), `avatar_file`.

### `DELETE /{child_id}`

Owner only.

### `GET /{child_id}/people`

`{ people: [{ user_id, name, email, role, access, avatar_url }] }`. The owning parent plus accepted parents and guardians.

### `GET /leaderboard?limit=10`

Children this account can see, ranked by points. `{ leaderboard: [{ rank, child_id, name, avatar_url, points }] }`.

### Invitations

`POST /invitations` JSON. Owner only. `email`, optional `role` (default `GUARDIAN`), optional `child_id`. Omit `child_id` to share every child on the profile. `201` invitation plus `detail`.

`GET /invitations` `{ sent: [...], received: [...] }`. Each item: `id`, `profile_id`, `child_id`, `email`, `role`, `is_accepted`, `created_at`. The code is emailed. It is not returned.

`POST /invitations/accept` JSON. Verified user. `code`. Email on the account must match the invite.

`DELETE /invitations/{invitation_id}` Owner only. Access ends immediately.

## Learning `/api/learning`

Verified account required. Creating, updating, and deleting skills and steps is admin only.

### Categories

`GET /categories` `{ categories: [{ id, name, description, thumbnail_url, skill_count }] }`.

`GET /categories/{category_id}` The same object plus `skills`, each skill as in the skill list.

Categories themselves are created in the admin portal, not here.

### Skills

`GET /skills` `{ skills: [ skill ] }`.

Skill: `id`, `title`, `overview`, `category_id`, `thumbnail_url`, `video_url`, `categories`, `step_count`, `game_type`. `game_type` is null when the skill has no game. One video per skill.

`GET /skills/{skill_id}` Skill plus `steps`.

Step: `id`, `skill_id`, `title`, `description`, `thumbnail_url`, `categories`, `likes`, `views`. Opening a step adds 1 view.

`POST /skills` multipart, admin. `category_id`, `title`, `overview`, optional `categories` (JSON string), optional `thumbnail_file`, optional `video_file`.

`PATCH /skills/{skill_id}` multipart, admin. Any of those fields. Sending a new file replaces the old one.

`DELETE /skills/{skill_id}` admin.

### Steps

`POST /skills/{skill_id}/steps` multipart, admin. Optional `title`, `description`, `categories` (JSON string), `thumbnail_file`.

`PATCH /steps/{step_id}` multipart, admin. Same fields.

`GET /steps/{step_id}`

`DELETE /steps/{step_id}` admin.

### Schedule

`GET /children/{child_id}/schedule` Anyone who can see the child. `{ schedule: [{ id, user_id, child_id, skill_id, skill_title, days, time_of_day }] }`.

`POST /schedule` JSON. Owner or invited parent. `child_id`, `skill_id`, `days`, `time_of_day`. One row per child and skill.

`PATCH /schedule/{schedule_id}` JSON. Optional `days`, `time_of_day`.

`DELETE /schedule/{schedule_id}`

### Feedback

`POST /feedback` multipart. `category`, `feedback`, optional `skill_id`, optional `step_id`, optional `media_file`.

A report requires `skill_id`. `step_id` is optional and must belong to that skill. A course request must not include `skill_id` or `step_id`.

`GET /feedback` Only the current user's feedback.

## Games `/api/game`

A skill has at most one game. The type is the whole game: every question is a quiz, or spelling, or drawing, or image guess.

Play payload (`GET /skill/{skill_id}` for a normal user) hides the correct option, the answer, and the hint text. Spelling still includes `letters`, the tile bank. `has_hint` is true or false. Admins receive the answers too.

Question: `id`, `text`, `image_url`, `has_hint`, `options: [{ id, text }]`, and `letters` for spelling.

### Content, admin only

`POST /skill/{skill_id}` JSON.

```json
{
  "game_type": "QUIZ",
  "questions": [
    {
      "text": "What first?",
      "hint": "Think water",
      "answer": null,
      "letters": null,
      "options": [
        { "text": "Water", "is_correct": true },
        { "text": "Skip", "is_correct": false }
      ]
    }
  ]
}
```

Quiz and image guess need at least two options and exactly one correct option. Spelling needs `answer` and `letters`. Drawing needs `answer` (the letter or word). Do not send an image URL. Upload it after create.

`POST /questions/{question_id}/image` multipart `image_file`.

`PATCH /{game_id}` JSON `{ "questions": [ ... ] }` replaces every question.

`DELETE /{game_id}`

### Play

`GET /skill/{skill_id}`

`GET /questions/{question_id}/hint` `{ question_id, hint }`. 404 if that question has no hint.

`POST /submit` JSON.

```json
{
  "child_id": 1,
  "answers": [
    { "question_id": 1, "option_id": 2, "used_hint": true },
    { "question_id": 3, "text": "zebra", "used_hint": false }
  ]
}
```

Use `option_id` for quiz and image guess. Use `text` for spelling and drawing. Send every question in the game exactly once. Image guess fails until every question has an uploaded image. The caller must be allowed to see that child.

Scoring, added to `child.points`, never below 0:

- Correct answer: 10
- Hint used on that question: minus 5, even if the answer is wrong
- All questions submitted: plus 25

A completed game pays 0 on a later submit.

```json
{
  "game_id": 1,
  "child_id": 1,
  "total_questions": 2,
  "correct_answers": 2,
  "hints_used": 1,
  "question_points": 15,
  "hint_cost": 5,
  "completion_bonus": 25,
  "points_earned": 40,
  "child_points": 140,
  "results": [{ "question_id": 1, "correct": true, "points": 5 }]
}
```

Already completed:

```json
{ "message": "Game already completed", "points_earned": 0, "score": 40, "child_points": 140 }
```

`GET /attempts/{child_id}` `{ attempts: [{ id, game_id, score, completed, completed_at }] }`.
