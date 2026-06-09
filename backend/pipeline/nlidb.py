import json
import logging
import re
from datetime import date
from typing import Any, TypedDict

from openai import AsyncOpenAI
from sqlalchemy import text

from backend.core.config import OPENAI_API_KEY, OPENAI_MODEL
from backend.core.database import get_session_factory

log = logging.getLogger("nlidb")

# ── User context ─────────────────────────────────────────────────────────────

class UserContext(TypedDict):
    user_id: int
    role: str        # "athlete" | "coach"
    team_id: int
    first_name: str


# ── OpenAI client (lazy init to avoid reading env at import time) ─────────────

_client: AsyncOpenAI | None = None


def get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(api_key=OPENAI_API_KEY)
    return _client


# ── Constants ─────────────────────────────────────────────────────────────────

BLOCKED_KEYWORDS = frozenset({
    "DROP", "DELETE", "INSERT", "UPDATE", "ALTER", "CREATE",
    "TRUNCATE", "EXEC", "EXECUTE", "GRANT", "REVOKE", "REPLACE",
    "MERGE", "CALL", "LOAD", "OUTFILE", "DUMPFILE",
})

COACHOPT_DOMAIN_CONTEXT = """\
ABOUT COACHOPT:
Coachopt is a sports health and performance monitoring platform. Athletes self-report
their physical and mental state through structured reports. Coaches monitor these
reports in dashboards. All ratings use a 1–10 scale.

REPORT TYPES:
- Daily report: Filled in each morning. Covers sleep, tiredness, energy,
  motivation, muscle soreness, food quantity and quality. Represents the athlete's
  current wellbeing state before training.
- Practice/Session report: Filled in after a training session. Covers overall
  performance, Red/Blue readiness (mental performance), physical status, whether the athlete was absent
  or trained with reduced load, and per-block details (exercise type, intensity, duration).
- Match report: Filled in after a game. Covers performance, physical form, mental
  performance, intensity, duration.
- Injury report: Athletes register injuries and rate their current severity.
- Physical test report: Results from standardized physical tests (e.g. strength, endurance).
"""

RATING_SCALE = """\
RATING SCALE (all ratings use a 1–10 scale):
- Higher is BETTER for: motivation, energy, performance, physical status, mental performance, \
healthy eating, nutrition quantity, readiness (Red/Blue status).
- Higher is WORSE for: tiredness, fatigue, muscle soreness, pain, injury severity.
Always interpret and explain values in light of this — never state a high tiredness score is positive \
or a low performance score is good.
"""

TERM_GLOSSARY = """\
SWEDISH TERM MAPPINGS:
- mental prestation = mental status = RedBlueStatusRating
- belastning = intensitet = "RPE (upplevd ansträngning)" → use parameter_id IN (2, 5) in reports_parameterreport
"""


# ── Static schema ─────────────────────────────────────────────────────────────

STATIC_SCHEMA: dict[str, dict[str, str]] = {
    # Users
    "auth_user": {
        "id": "INT",
        "username": "VARCHAR",
        "first_name": "VARCHAR",
        "last_name": "VARCHAR",
        "email": "VARCHAR",
    },
    # Teams & structure
    "home_team": {
        "id": "INT",
        "name": "TEXT",
        "description": "TEXT",
        "created_at": "DATETIME",
    },
    "home_subteam": {
        "id": "INT",
        "name": "TEXT",
        "description": "TEXT",
        "created_at": "DATETIME",
        "team_id": "INT",
    },
    "home_teammember": {
        "id": "INT",
        "team_id": "INT",
        "user_id": "INT",
    },
    "home_subteammember": {
        "id": "INT",
        "subTeam_id": "INT",
        "user_id": "INT",
    },
    "home_teamadmin": {
        "id": "INT",
        "admin_id": "INT",
        "teamRelated_id": "INT",
    },
    "home_teamuserprofile": {
        "id": "INT",
        "teamMember_id": "INT",
        "user_id": "INT",
    },
    "home_exercise": {
        "id": "INT",
        "exerciseName": "TEXT",
        "team_id": "INT",
    },
    # Player goals & notes
    "home_teamuserdevelopmentgoal": {
        "id": "INT",
        "goal": "TEXT",
        "category": "TEXT",
        "how": "TEXT",
        "dueDate": "TEXT",
        "archived": "TEXT",
        "createdAt": "TEXT",
        "createdBy_id": "INT",
        "teamUserProfile_id": "INT",
    },
    "home_teamuserresultgoal": {
        "id": "INT",
        "goal": "TEXT",
        "dueDate": "TEXT",
        "archived": "TEXT",
        "createdAt": "TEXT",
        "createdBy_id": "INT",
        "teamUserProfile_id": "INT",
    },
    "home_teamusernote": {
        "id": "INT",
        "notes": "TEXT",
        "archived": "TEXT",
        "createdAt": "TEXT",
        "createdBy_id": "INT",
        "teamUserProfile_id": "INT",
    },
    "home_teamuserstickyinfo": {
        "id": "INT",
        "headLine": "TEXT",
        "userInfo": "TEXT",
        "createdAt": "TEXT",
        "createdBy_id": "INT",
        "teamUserProfile_id": "INT",
    },
    # Schedule
    "practice_schedule_session": {
        "id": "INT",
        "date": "DATE",
        "startTime": "TIME",
        "endTime": "TIME",
        "coaches": "TEXT",
        "coachNotes": "TEXT",
        "where": "TEXT",
        "wholeTeam": "TEXT",
        "playerAssignment": "TEXT",
        "subTeamAssignment": "TEXT",
        "createdAt": "DATETIME",
        "createdBy_id": "INT",
        "team_id": "INT",
    },
    "practice_schedule_matchevent": {
        "id": "INT",
        "date": "DATE",
        "startTime": "TIME",
        "endTime": "TIME",
        "opponent": "TEXT",
        "description": "TEXT",
        "coachNotes": "TEXT",
        "where": "TEXT",
        "wholeTeam": "TEXT",
        "playerAssignment": "TEXT",
        "subTeamAssignment": "TEXT",
        "createdAt": "DATETIME",
        "createdBy_id": "INT",
        "team_id": "INT",
    },
    "practice_schedule_trainingperiod": {
        "id": "INT",
        "name": "TEXT",
        "description": "TEXT",
        "startDate": "DATE",
        "endDate": "DATE",
        "coachNotes": "TEXT",
        "wholeTeam": "TEXT",
        "playerAssignment": "TEXT",
        "subTeamAssignment": "TEXT",
        "createdAt": "DATETIME",
        "createdBy_id": "INT",
        "team_id": "INT",
    },
    "practice_schedule_trainingprogram": {
        "id": "INT",
        "name": "TEXT",
        "description": "TEXT",
        "createdAt": "DATETIME",
        "createdBy_id": "INT",
        "team_id": "INT",
    },
    "practice_schedule_trainingprogramexercise": {
        "id": "INT",
        "name": "TEXT",
        "sets": "INT",
        "reps": "INT",
        "activeTime": "TEXT",
        "restTime": "TEXT",
        "intensity": "TEXT",
        "intensityUnit": "TEXT",
        "timeUnit": "TEXT",
        "comment": "TEXT",
    },
    "practice_schedule_exercisetosessionrelation": {
        "id": "INT",
        "intensity": "FLOAT",
        "duration": "INT",
        "comment": "TEXT",
        "session_id": "INT",
        "sessionType_id": "INT",
        "trainingProgram_id": "INT",
    },
    "practice_schedule_recurringsessionrelation": {
        "id": "INT",
        "parentSession_id": "INT",
        "recurringSession_id": "INT",
    },
    "practice_schedule_playersessionrelation": {
        "id": "INT",
        "session_id": "INT",
        "user_id": "INT",
    },
    "practice_schedule_playermatchrelation": {
        "id": "INT",
        "match_id": "INT",
        "user_id": "INT",
    },
    "practice_schedule_playertrainingperiodrelation": {
        "id": "INT",
        "trainingPeriod_id": "INT",
        "user_id": "INT",
    },
    "practice_schedule_subteamsessionrelation": {
        "id": "INT",
        "session_id": "INT",
        "subTeam_id": "INT",
    },
    "practice_schedule_subteammatchrelation": {
        "id": "INT",
        "match_id": "INT",
        "subTeam_id": "INT",
    },
    "practice_schedule_subteamtrainingperiodrelation": {
        "id": "INT",
        "subTeam_id": "INT",
        "trainingPeriod_id": "INT",
    },
    # Reports
    "reports_genericreport": {
        "id": "INT",
        "date": "DATETIME",
        "ReportType": "VARCHAR",
        "user_id": "INT",
        "session_id": "INT",
        "match_id": "INT",
    },
    "reports_sleepreport": {
        "id": "INT",
        "date": "DATETIME",
        "hoursSlept": "FLOAT",
        "tierdnessRating": "INT",
        "comment": "TEXT",
        "user_id": "INT",
    },
    "reports_morningreport": {
        "id": "INT",
        "date": "DATETIME",
        "hoursSlept": "FLOAT",
        "energyLevelRating": "INT",
        "muscleSorenessRating": "INT",
        "motivationRating": "INT",
        "quantityEatenRating": "INT",
        "healthyEatenRating": "INT",
        "comment": "TEXT",
        "user_id": "INT",
    },
    "reports_matchreport": {
        "id": "INT",
        "date": "DATETIME",
        "intensityRating": "INT",
        "duration": "INT",
        "performanceRating": "INT",
        "physicalFormRating": "INT",
        "mentalPerformanceRating": "INT",
        "comment": "TEXT",
        "user_id": "INT",
    },
    "reports_mentalstatusreport": {
        "id": "INT",
        "date": "DATETIME",
        "motivationRating": "INT",
        "energyLevelRating": "INT",
        "comment": "TEXT",
        "user_id": "INT",
    },
    "reports_nutritionevaluationreport": {
        "id": "INT",
        "date": "DATETIME",
        "quantityRating": "INT",
        "healthyRating": "INT",
        "scheduledEatingRating": "INT",
        "comment": "TEXT",
        "user_id": "INT",
    },
    "reports_practiceevaluationreport": {
        "id": "INT",
        "date": "DATETIME",
        "performanceRating": "INT",
        "RedBlueStatusRating": "INT",
        "physicalStatusRating": "INT",
        "comment": "TEXT",
        "abcense": "BOOL",
        "abcenseReason": "TEXT",
        "reducedTraining": "BOOL",
        "reducedTrainingReason": "TEXT",
        "user_id": "INT",
        "session_id": "INT",
    },
    "reports_sessionblockreport": {
        "id": "INT",
        "intensityRating": "INT",
        "duration": "INT",
        "exercise_id": "INT",
        "trainingProgram_id": "INT",
        "practiceEvaluationReport_id": "INT",
    },
    "reports_injury": {
        "id": "INT",
        "name": "TEXT",
        "description": "TEXT",
        "startDate": "DATETIME",
        "recovered": "BOOL",
        "user_id": "INT",
    },
    "reports_injuryreport": {
        "id": "INT",
        "severeness": "TEXT",
        "createdAt": "DATETIME",
        "injury_id": "INT",
        "report_id": "INT",
    },
    "reports_reportparameter": {
        "id": "INT",
        "parameterName": "TEXT",
        "reportType": "VARCHAR",
        "answerType": "VARCHAR",
        "weekday": "INT",
        "isActive": "BOOL",
        "isDefault": "BOOL",
        "highIsGood": "BOOL",
        "description": "TEXT",
        "team_id": "INT",
    },
    "reports_parameterreport": {
        "id": "INT",
        "booleanAnswer": "TEXT",
        "numberAnswer": "TEXT",
        "textAnswer": "TEXT",
        "ratingAnswer": "TEXT",
        "parameter_id": "INT",
        "report_id": "INT",
    },
    "reports_reportparameteruserrelation": {
        "id": "INT",
        "reportParameter_id": "INT",
        "user_id": "INT",
    },
    "reports_reportparametersubteamrelation": {
        "id": "INT",
        "reportParameter_id": "INT",
        "subTeam_id": "INT",
    },
    "reports_dailyreportparameteruseraccumulation": {
        "id": "INT",
        "numReports": "TEXT",
        "totalValue": "TEXT",
        "latestReport": "DATETIME",
        "latestValue": "TEXT",
        "reportParameter_id": "INT",
        "user_id": "INT",
    },
    # Physical tests
    "tests_physicaltest": {
        "id": "INT",
        "testName": "TEXT",
        "unit": "TEXT",
    },
    "tests_testbattery": {
        "id": "INT",
        "batteryName": "TEXT",
        "team_id": "INT",
    },
    "tests_batterytestrelation": {
        "id": "INT",
        "battery_id": "INT",
        "testAccosiated_id": "INT",
    },
    "tests_testresult": {
        "id": "INT",
        "result": "TEXT",
        "testDate": "DATETIME",
        "physicalTest_id": "INT",
        "battery_id": "INT",
        "user_id": "INT",
    },
}

STATIC_FOREIGN_KEYS: list[str] = [
    # auth_user links
    "auth_user.id = home_teammember.user_id",
    "auth_user.id = home_subteammember.user_id",
    "auth_user.id = home_teamadmin.admin_id",
    "auth_user.id = home_teamuserprofile.user_id",
    "auth_user.id = home_teamuserdevelopmentgoal.createdBy_id",
    "auth_user.id = home_teamuserresultgoal.createdBy_id",
    "auth_user.id = home_teamusernote.createdBy_id",
    "auth_user.id = home_teamuserstickyinfo.createdBy_id",
    "auth_user.id = practice_schedule_session.createdBy_id",
    "auth_user.id = practice_schedule_matchevent.createdBy_id",
    "auth_user.id = practice_schedule_trainingprogram.createdBy_id",
    "auth_user.id = practice_schedule_subteamtrainingperiodrelation.createdBy_id",
    "auth_user.id = practice_schedule_playersessionrelation.user_id",
    "auth_user.id = practice_schedule_playermatchrelation.user_id",
    "auth_user.id = practice_schedule_playertrainingperiodrelation.user_id",
    "auth_user.id = reports_genericreport.user_id",
    "auth_user.id = reports_sleepreport.user_id",
    "auth_user.id = reports_morningreport.user_id",
    "auth_user.id = reports_matchreport.user_id",
    "auth_user.id = reports_mentalstatusreport.user_id",
    "auth_user.id = reports_nutritionevaluationreport.user_id",
    "auth_user.id = reports_practiceevaluationreport.user_id",
    "auth_user.id = reports_injury.user_id",
    "auth_user.id = reports_reportparameteruserrelation.user_id",
    "auth_user.id = reports_dailyreportparameteruseraccumulation.user_id",
    "auth_user.id = tests_testresult.user_id",
    # Team structure
    "home_team.id = home_subteam.team_id",
    "home_team.id = home_teammember.team_id",
    "home_team.id = home_exercise.team_id",
    "home_team.id = home_teamadmin.teamRelated_id",
    "home_team.id = practice_schedule_session.team_id",
    "home_team.id = practice_schedule_matchevent.team_id",
    "home_team.id = practice_schedule_trainingprogram.team_id",
    "home_team.id = practice_schedule_subteamtrainingperiodrelation.team_id",
    "home_team.id = reports_practiceevaluationreport.team_id",
    "home_team.id = reports_reportparameter.team_id",
    "home_team.id = tests_testbattery.team_id",
    "home_subteam.id = home_subteammember.subTeam_id",
    "home_subteam.id = practice_schedule_subteamsessionrelation.subTeam_id",
    "home_subteam.id = practice_schedule_subteammatchrelation.subTeam_id",
    "home_subteam.id = practice_schedule_subteamtrainingperiodrelation.subTeam_id",
    "home_subteam.id = reports_reportparametersubteamrelation.subTeam_id",
    "home_teammember.id = home_teamuserprofile.teamMember_id",
    "home_teamuserprofile.id = home_teamuserdevelopmentgoal.teamUserProfile_id",
    "home_teamuserprofile.id = home_teamuserresultgoal.teamUserProfile_id",
    "home_teamuserprofile.id = home_teamusernote.teamUserProfile_id",
    "home_teamuserprofile.id = home_teamuserstickyinfo.teamUserProfile_id",
    # Schedule relations
    "home_exercise.id = practice_schedule_exercisetosessionrelation.sessionType_id",
    "home_exercise.id = reports_sessionblockreport.exercise_id",
    "practice_schedule_session.id = practice_schedule_exercisetosessionrelation.session_id",
    "practice_schedule_session.id = practice_schedule_playersessionrelation.session_id",
    "practice_schedule_session.id = practice_schedule_subteamsessionrelation.session_id",
    "practice_schedule_session.id = practice_schedule_recurringsessionrelation.parentSession_id",
    "practice_schedule_session.id = practice_schedule_recurringsessionrelation.recurringSession_id",
    "practice_schedule_session.id = reports_genericreport.session_id",
    "practice_schedule_session.id = reports_practiceevaluationreport.session_id",
    "practice_schedule_matchevent.id = practice_schedule_playermatchrelation.match_id",
    "practice_schedule_matchevent.id = practice_schedule_subteammatchrelation.match_id",
    "practice_schedule_matchevent.id = reports_genericreport.match_id",
    "practice_schedule_trainingperiod.id = practice_schedule_playertrainingperiodrelation.trainingPeriod_id",
    "practice_schedule_trainingperiod.id = practice_schedule_subteamtrainingperiodrelation.trainingPeriod_id",
    "practice_schedule_trainingprogram.id = practice_schedule_exercisetosessionrelation.trainingProgram_id",
    "practice_schedule_trainingprogram.id = reports_sessionblockreport.trainingProgram_id",
    # Reports
    "reports_reportparameter.id = reports_reportparameteruserrelation.reportParameter_id",
    "reports_reportparameter.id = reports_reportparametersubteamrelation.reportParameter_id",
    "reports_reportparameter.id = reports_parameterreport.parameter_id",
    "reports_reportparameter.id = reports_dailyreportparameteruseraccumulation.reportParameter_id",
    "reports_genericreport.id = reports_injuryreport.report_id",
    "reports_genericreport.id = reports_sessionblockreport.practiceEvaluationReport_id",
    "reports_genericreport.id = reports_parameterreport.report_id",
    "reports_injury.id = reports_injuryreport.injury_id",
    # Tests
    "tests_testbattery.id = tests_batterytestrelation.battery_id",
    "tests_testbattery.id = tests_testresult.battery_id",
    "tests_physicaltest.id = tests_batterytestrelation.testAccosiated_id",
    "tests_physicaltest.id = tests_testresult.physicalTest_id",
]

SAMPLE_ROWS: dict[str, list[dict]] = {
    "reports_reportparameter": [
        {"id": 1, "parameterName": "Stressnivå", "reportType": "DAILY", "team_id": 1},
        {"id": 2, "parameterName": "RPE (upplevd ansträngning)", "reportType": "SESSION", "team_id": 1},
        {"id": 3, "parameterName": "Matchkommentar", "reportType": "MATCH", "team_id": 1},
        {"id": 4, "parameterName": "Stressnivå", "reportType": "DAILY", "team_id": 2},
        {"id": 5, "parameterName": "RPE (upplevd ansträngning)", "reportType": "SESSION", "team_id": 2},
        {"id": 6, "parameterName": "Matchkommentar", "reportType": "MATCH", "team_id": 2},
    ],
    "auth_user": [
        {"id": 4, "username": "romina.olyaee", "first_name": "Romina", "last_name": "Olyaee", "email": "romina.olyaee@rig.se"},
        {"id": 9, "username": "fiona.hallberg", "first_name": "Fiona", "last_name": "Hallberg", "email": "fiona.hallberg@eurocenter.se"},
    ],
}

_COLS_CACHE: dict[str, set[str]] = {
    t.lower(): {c.lower() for c in cols.keys()}
    for t, cols in STATIC_SCHEMA.items()
}

# ── Few-shot examples ─────────────────────────────────────────────────────────
# {user_id} and {team_id} are substituted at runtime from UserContext.

FEW_SHOT_EXAMPLES: list[tuple[str, str]] = [
    (
        "Hur många träningspass har jag gjort den här veckan?",
        """\
SELECT
    datum,
    ELT(WEEKDAY(datum) + 1,
        'Måndag','Tisdag','Onsdag','Torsdag','Fredag','Lördag','Söndag') AS dag,
    antal_pass
FROM (
    SELECT
        DATE(date)  AS datum,
        COUNT(*)    AS antal_pass
    FROM reports_practiceevaluationreport
    WHERE user_id = {user_id}
      AND abcense = 0
      AND DATE(date) >= DATE(DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE()) DAY))
      AND DATE(date) <= CURDATE()
    GROUP BY DATE(date)
) daily
UNION ALL
SELECT NULL, 'Totalt denna vecka', COUNT(*)
FROM reports_practiceevaluationreport
WHERE user_id = {user_id}
  AND abcense = 0
  AND DATE(date) >= DATE(DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE()) DAY))
  AND DATE(date) <= CURDATE()
ORDER BY datum
LIMIT 200;""",
    ),
    (
        "Vilken belastning har jag skattat i veckan?",
        """\
SELECT
    ELT(WEEKDAY(datum) + 1,
        'Måndag','Tisdag','Onsdag','Torsdag','Fredag','Lördag','Söndag') AS dag,
    datum,
    snitt_belastning
FROM (
    SELECT
        DATE(gr.date)                                         AS datum,
        ROUND(AVG(CAST(pr.ratingAnswer AS DECIMAL(3,1))), 1) AS snitt_belastning
    FROM reports_parameterreport pr
    JOIN reports_genericreport gr ON pr.report_id = gr.id
    WHERE pr.parameter_id IN (2, 5)
      AND pr.ratingAnswer IS NOT NULL
      AND gr.user_id = {user_id}
      AND DATE(gr.date) >= DATE(DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE()) DAY))
      AND DATE(gr.date) <= CURDATE()
    GROUP BY DATE(gr.date)
) daily
UNION ALL
SELECT 'Veckosnitt (mån–idag)', NULL,
    ROUND(AVG(CAST(pr.ratingAnswer AS DECIMAL(3,1))), 1)
FROM reports_parameterreport pr
JOIN reports_genericreport gr ON pr.report_id = gr.id
WHERE pr.parameter_id IN (2, 5)
  AND pr.ratingAnswer IS NOT NULL
  AND gr.user_id = {user_id}
  AND DATE(gr.date) >= DATE(DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE()) DAY))
  AND DATE(gr.date) <= CURDATE()
ORDER BY datum
LIMIT 200;""",
    ),
    (
        "Hur har jag sovit i veckan?",
        """\
SELECT date, hoursSlept, tierdnessRating, comment
FROM reports_sleepreport
WHERE user_id = {user_id}
  AND DATE(date) >= DATE(DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE()) DAY))
  AND DATE(date) <= CURDATE()
ORDER BY date DESC
LIMIT 7;""",
    ),
    (
        "Hur har jag sovit den här veckan jämfört med förra veckan?",
        """\
SELECT 'Denna vecka' AS vecka, date, hoursSlept, tierdnessRating, comment
FROM reports_sleepreport
WHERE user_id = {user_id}
  AND DATE(date) >= DATE(DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE()) DAY))
  AND DATE(date) <= CURDATE()
UNION ALL
SELECT 'Förra veckan', date, hoursSlept, tierdnessRating, comment
FROM reports_sleepreport
WHERE user_id = {user_id}
  AND DATE(date) >= DATE(DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE()) + 7 DAY))
  AND DATE(date) <= DATE(DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE()) + 1 DAY))
ORDER BY date DESC
LIMIT 14;""",
    ),
    (
        "Vilka träningspass har jag haft i veckan?",
        """\
SELECT s.id, s.date, s.startTime, s.endTime, s.coaches, s.coachNotes, s.`where`
FROM practice_schedule_session s
LEFT JOIN practice_schedule_playersessionrelation psr
  ON psr.session_id = s.id AND psr.user_id = {user_id}
LEFT JOIN home_subteammember stm
  ON stm.user_id = {user_id}
LEFT JOIN practice_schedule_subteamsessionrelation stsr
  ON stsr.session_id = s.id AND stsr.subTeam_id = stm.subTeam_id
WHERE s.team_id = {team_id}
  AND s.date >= DATE(DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE()) DAY))
  AND s.date <= CURDATE()
  AND (
    s.wholeTeam = 'true'
    OR psr.user_id = {user_id}
    OR stsr.subTeam_id IS NOT NULL
  )
ORDER BY s.date ASC, s.startTime ASC
LIMIT 200;""",
    ),
    (
        "Hur mycket har jag tränat jämfört med gruppen den här veckan?",
        """\
WITH daily_stats AS (
    SELECT
        DATE(per.date)                                       AS datum,
        tm.user_id,
        COUNT(CASE WHEN per.abcense = 0 THEN 1 END)         AS genomförda_pass,
        ROUND(SUM(
            CASE WHEN per.abcense = 0
            THEN TIMESTAMPDIFF(MINUTE, s.startTime, s.endTime) / 60.0
            ELSE 0 END
        ), 1)                                                AS tränade_timmar
    FROM home_teammember tm
    LEFT JOIN reports_practiceevaluationreport per
        ON per.user_id = tm.user_id
        AND DATE(per.date) >= DATE(DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE()) DAY))
        AND DATE(per.date) <= CURDATE()
    LEFT JOIN practice_schedule_session s ON s.id = per.session_id
    WHERE tm.team_id = {team_id}
    GROUP BY DATE(per.date), tm.user_id
)
SELECT datum, dag, mina_pass, mina_timmar, gruppsnitt_pass, gruppsnitt_timmar
FROM (
    SELECT
        datum,
        ELT(WEEKDAY(datum) + 1,
            'Måndag','Tisdag','Onsdag','Torsdag','Fredag','Lördag','Söndag') AS dag,
        MAX(CASE WHEN user_id = {user_id} THEN genomförda_pass END) AS mina_pass,
        MAX(CASE WHEN user_id = {user_id} THEN tränade_timmar END)  AS mina_timmar,
        ROUND(AVG(genomförda_pass), 1)                               AS gruppsnitt_pass,
        ROUND(AVG(tränade_timmar), 1)                                AS gruppsnitt_timmar
    FROM daily_stats
    GROUP BY datum
) aggregated
ORDER BY datum
LIMIT 200;""",
    ),
    (
        "Hur har gruppens sömn sett ut senaste månaden?",
        """\
SELECT datum, dag, snitt_timmar, snitt_trötthet, antal_spelare
FROM (
    SELECT
        DATE(sr.date)                        AS datum,
        ELT(WEEKDAY(DATE(sr.date)) + 1,
            'Måndag','Tisdag','Onsdag','Torsdag','Fredag','Lördag','Söndag') AS dag,
        ROUND(AVG(sr.hoursSlept), 1)         AS snitt_timmar,
        ROUND(AVG(sr.tierdnessRating), 1)    AS snitt_trötthet,
        COUNT(DISTINCT sr.user_id)           AS antal_spelare
    FROM reports_sleepreport sr
    JOIN home_teammember tm ON tm.user_id = sr.user_id
    WHERE tm.team_id = {team_id}
      AND DATE(sr.date) >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)
      AND DATE(sr.date) <= CURDATE()
    GROUP BY DATE(sr.date)
) daily
ORDER BY datum
LIMIT 200;""",
    ),
    (
        "Jämför gruppens genomsnittliga sömn den här veckan jämfört med förra veckan.",
        """\
SELECT vecka, datum, dag, snitt_timmar, snitt_trötthet, antal_spelare
FROM (
    SELECT 'Denna vecka' AS vecka, DATE(sr.date) AS datum,
        ELT(WEEKDAY(DATE(sr.date)) + 1,
            'Måndag','Tisdag','Onsdag','Torsdag','Fredag','Lördag','Söndag') AS dag,
        ROUND(AVG(sr.hoursSlept), 1)      AS snitt_timmar,
        ROUND(AVG(sr.tierdnessRating), 1) AS snitt_trötthet,
        COUNT(DISTINCT sr.user_id)        AS antal_spelare,
        1 AS sort_order
    FROM reports_sleepreport sr
    JOIN home_teammember tm ON tm.user_id = sr.user_id
    WHERE tm.team_id = {team_id}
      AND DATE(sr.date) >= DATE(DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE()) DAY))
      AND DATE(sr.date) <= CURDATE()
    GROUP BY DATE(sr.date)
    UNION ALL
    SELECT 'Förra veckan', DATE(sr.date),
        ELT(WEEKDAY(DATE(sr.date)) + 1,
            'Måndag','Tisdag','Onsdag','Torsdag','Fredag','Lördag','Söndag'),
        ROUND(AVG(sr.hoursSlept), 1),
        ROUND(AVG(sr.tierdnessRating), 1),
        COUNT(DISTINCT sr.user_id), 2
    FROM reports_sleepreport sr
    JOIN home_teammember tm ON tm.user_id = sr.user_id
    WHERE tm.team_id = {team_id}
      AND DATE(sr.date) >= DATE(DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE()) + 7 DAY))
      AND DATE(sr.date) <= DATE(DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE()) + 1 DAY))
    GROUP BY DATE(sr.date)
    UNION ALL
    SELECT 'Snitt denna vecka', NULL, NULL,
        ROUND(AVG(sr.hoursSlept), 1), ROUND(AVG(sr.tierdnessRating), 1),
        COUNT(DISTINCT sr.user_id), 3
    FROM reports_sleepreport sr
    JOIN home_teammember tm ON tm.user_id = sr.user_id
    WHERE tm.team_id = {team_id}
      AND DATE(sr.date) >= DATE(DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE()) DAY))
      AND DATE(sr.date) <= CURDATE()
    UNION ALL
    SELECT 'Snitt förra veckan', NULL, NULL,
        ROUND(AVG(sr.hoursSlept), 1), ROUND(AVG(sr.tierdnessRating), 1),
        COUNT(DISTINCT sr.user_id), 4
    FROM reports_sleepreport sr
    JOIN home_teammember tm ON tm.user_id = sr.user_id
    WHERE tm.team_id = {team_id}
      AND DATE(sr.date) >= DATE(DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE()) + 7 DAY))
      AND DATE(sr.date) <= DATE(DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE()) + 1 DAY))
) combined
ORDER BY sort_order, datum
LIMIT 200;""",
    ),
]


def _build_few_shot_prompt(ctx: UserContext) -> str:
    uid = ctx["user_id"]
    tid = ctx["team_id"]
    blocks = []
    for question, sql_template in FEW_SHOT_EXAMPLES:
        sql = sql_template.replace("{user_id}", str(uid)).replace("{team_id}", str(tid))
        blocks.append(f"Q: {question}\nSQL:\n{sql}")
    return "\n\n".join(blocks)


def _build_user_context(ctx: UserContext) -> str:
    user_id = ctx["user_id"]
    team_id = ctx["team_id"]
    first_name = ctx["first_name"]
    if ctx["role"] == "athlete":
        return (
            f"You are serving athlete '{first_name}' (user_id={user_id}, team_id={team_id}). "
            f"Only generate queries that filter on user_id={user_id}. "
            f"Never return data belonging to other users."
        )
    else:  # coach
        return (
            f"You are serving coach '{first_name}' (user_id={user_id}, team_id={team_id}). "
            f"You may query data for any user within team_id={team_id}. "
            f"Always scope queries to team_id={team_id} unless a specific user within that team is requested."
        )


def _build_schema_prompt() -> str:
    lines = []
    for table, columns in STATIC_SCHEMA.items():
        lines.append(f"  {table}({', '.join(f'{col} {dtype}' for col, dtype in columns.items())})")
        if table in SAMPLE_ROWS:
            for row in SAMPLE_ROWS[table]:
                lines.append(f"  /* sample row: {json.dumps(row, ensure_ascii=False)} */")
    tables = "\n".join(lines)
    fks = ", ".join(STATIC_FOREIGN_KEYS)
    return f"{tables}\nForeign_keys = [{fks}]"


# ── SQL generation ────────────────────────────────────────────────────────────

async def generate_sql(user_input: str, ctx: UserContext, context: str = "", query_data: str = "") -> str:
    print(f"\n[NLIDB] generate_sql called")
    log.info(f"[NLIDB]   user input : {user_input!r}")
    if context:
        log.info(f"[NLIDB]   context injected:\n    {context}")
    else:
        log.info(f"[NLIDB]   context : (ingen)")
    if query_data:
        preview = query_data[:300] + ("..." if len(query_data) > 300 else "")
        log.info(f"[NLIDB]   query_data injected (preview):\n    {preview}")
    else:
        log.info(f"[NLIDB]   query_data : (ingen)")

    schema_text = _build_schema_prompt()
    user_context = _build_user_context(ctx)
    context_section = (
        f"CONVERSATION CONTEXT (background from earlier in this session — entries marked [SENASTE] "
        f"are most recent and carry the most weight; entries marked [ÄLDRE] are older background):\n"
        f"{context}\n\n"
        f"IMPORTANT: The user's CURRENT QUESTION is always the primary directive — answer exactly "
        f"what is asked now. Context is a secondary aid only: use it to resolve pronouns and "
        f"references like 'dessa', 'de', 'dem', 'samma spelare', 'av dessa', 'bland dem', and to "
        f"understand the overall conversation thread. Never let older context override or redirect "
        f"the current question. When [SENASTE] and [ÄLDRE] entries conflict, always follow [SENASTE].\n"
        f"Each context entry may contain:\n"
        f"- 'Ämne' — the topic of that turn (e.g. sömn, träningsintensitet). Use this to resolve "
        f"vague pronouns like 'det', 'den', 'samma sak' — they refer to the [SENASTE] entry's Ämne.\n"
        f"- 'Datumintervall' — the exact date range queried that turn. Use this as the authoritative "
        f"anchor when resolving relative time references like 'veckan innan det', 'perioden dessförinnan', "
        f"'samma period'. Compute new date ranges relative to that interval, not relative to today.\n\n"
        if context else ""
    )
    if query_data:
        try:
            preview_rows = json.loads(query_data)[:3]
            query_data_preview = json.dumps(preview_rows, ensure_ascii=False, default=str)
        except Exception:
            query_data_preview = query_data[:500]
        query_data_section = (
            f"PREVIOUS QUERY DATA (preview — first 3 rows from the last SQL result — if the user's question "
            f"can be answered directly from this data without a new database query, respond with "
            f"exactly the single word: CONTEXT_ANSWER — and nothing else):\n{query_data_preview}\n\n"
        )
    else:
        query_data_section = ""
    few_shot_section = (
        f"EXAMPLES:\n{_build_few_shot_prompt(ctx)}\n\n"
    )

    system_prompt = (
        "You are a MySQL query generator for a sports training and health tracking system.\n\n"
        f"USER CONTEXT:\n{user_context}\n\n"
        "DATABASE SCHEMA:\n"
        f"{schema_text}\n\n"
        f"{few_shot_section}"
        f"{context_section}"
        f"{query_data_section}"
        f"{TERM_GLOSSARY}\n"
        "Generate a valid MySQL SELECT query. Use exact table/column names from the schema.\n"
        "Return ONLY the raw SQL — no markdown, no explanation, no JSON.\n\n"
        "RULES:\n"
        "- Only SELECT queries. Always use LIMIT 200. No DDL/DML, no SQL comments.\n"
        "- Column aliases must be fully descriptive (e.g. 'sovlangd_timmar', 'antal_pass'). Never use cryptic names ('c', 'avg', 'col1'). Skip alias if column name is already clear.\n"
        "- Never use AVG/SUM/COUNT alone for time-period questions. Return individual rows (one per entry, with date + value) — the explanation layer computes aggregates.\n\n"
        "TIME RULES:\n"
        "- denna vecka/i veckan → DATE >= DATE(DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE()) DAY)) AND DATE <= CURDATE()\n"
        "- förra veckan → DATE >= DATE(DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE())+7 DAY)) AND DATE <= DATE(DATE_SUB(CURDATE(), INTERVAL WEEKDAY(CURDATE())+1 DAY))\n"
        "- senaste månaden → DATE >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)\n"
        "- Never use YEARWEEK() or INTERVAL 6 DAY for weekly queries.\n"
        "- Vague/no time expression ('har haft', 'brukar', 'senaste tiden', 'generellt', etc.) → default to INTERVAL 28 DAY. Never flag as UNCLEAR_QUESTION for this reason.\n\n"
        "ATTENDANCE RULE: For questions about absences/attendance, return ALL practiceevaluationreport rows for the period including abcense and abcenseReason. Never filter by abcense=1.\n\n"
        "SPECIAL RESPONSES — return exactly one word, no SQL:\n"
        "- Greeting/farewell only ('hej', 'hejsan', 'hallå', 'hej då', 'ha det bra') → GREETING\n"
        "- Thanks only ('tack', 'tack så mycket', 'tusen tack') → THANKS\n"
        "- Unrelated to sports/health/training → CANNOT_ANSWER\n"
        "- Sports/health question too vague to query → UNCLEAR_QUESTION (exception: resolve 'dessa'/'de'/'dem'/'samma' from context and generate SQL instead)\n"
        "- Requires analysis/causation/correlation ('varför mår jag sämre?', 'vad orsakar...') → ANALYTICAL_QUESTION"
    )

    log.info(f"[NLIDB]   calling LLM ({OPENAI_MODEL}) for SQL generation ...")
    response = await get_client().responses.create(
        model=OPENAI_MODEL,
        input=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_input},
        ],
        temperature=0.0,
    )

    sql = response.output_text.strip()
    u = response.usage
    log.info(f"[NLIDB]   LLM response (raw SQL):\n    {sql}")
    log.info(f"[NLIDB]   tokens — in: {u.input_tokens}, out: {u.output_tokens}, tot: {u.input_tokens + u.output_tokens}")
    return sql


# ── SQL validation ────────────────────────────────────────────────────────────

def validate_sql(sql: str) -> tuple[bool, str]:
    print(f"\n[NLIDB] validate_sql called")
    log.info(f"[NLIDB]   sql : {sql!r}")

    if not sql or not sql.strip():
        log.info(f"[NLIDB]   FAIL — empty SQL")
        return False, "Empty SQL"

    sql_stripped = sql.strip()
    sql_upper = sql_stripped.upper()

    if not (sql_upper.startswith("SELECT") or sql_upper.startswith("WITH")):
        log.info(f"[NLIDB]   FAIL — does not start with SELECT or WITH")
        return False, "Only SELECT queries are allowed"

    for kw in BLOCKED_KEYWORDS:
        if re.search(r"\b" + kw + r"\b", sql_upper):
            log.info(f"[NLIDB]   FAIL — blocked keyword: {kw}")
            return False, f"Blocked keyword detected: {kw}"

    allowed_tables = set(_COLS_CACHE)

    for match in re.finditer(
        r"\b(?:FROM|JOIN)\s+[`\"]?(\w+)[`\"]?", sql_stripped, re.IGNORECASE
    ):
        table = match.group(1).lower()
        if table not in allowed_tables:
            log.info(f"[NLIDB]   FAIL — unknown table: {table}")
            return False, f"Table not in whitelist: {table}"

    for match in re.finditer(r"[`\"]?(\w+)[`\"]?\.[`\"]?(\w+)[`\"]?", sql_stripped):
        tbl = match.group(1).lower()
        col = match.group(2).lower()
        if tbl in _COLS_CACHE and col not in _COLS_CACHE[tbl]:
            log.info(f"[NLIDB]   FAIL — unknown column: {tbl}.{col}")
            return False, f"Column '{col}' not found in table '{tbl}'"

    log.info(f"[NLIDB]   PASS — SQL is valid")
    return True, ""


# ── Limit enforcement ─────────────────────────────────────────────────────────

def enforce_limit(sql: str) -> str:
    print(f"\n[NLIDB] enforce_limit called")
    sql = sql.rstrip(";").strip()

    limit_match = re.search(r"\bLIMIT\s+(\d+)\b", sql, re.IGNORECASE)
    if limit_match:
        original = int(limit_match.group(1))
        if original > 200:
            sql = re.sub(r"\bLIMIT\s+\d+\b", "LIMIT 200", sql, flags=re.IGNORECASE)
            log.info(f"[NLIDB]   LIMIT {original} clamped to 200")
        else:
            log.info(f"[NLIDB]   LIMIT {original} kept as-is")
    else:
        sql = f"{sql} LIMIT 200"
        log.info(f"[NLIDB]   no LIMIT found — appended LIMIT 200")

    log.info(f"[NLIDB]   final sql : {sql}")
    return sql


# ── Execution ─────────────────────────────────────────────────────────────────

async def execute_sql(sql: str) -> list[dict[str, Any]]:
    print(f"\n[NLIDB] execute_sql called")
    log.info(f"[NLIDB]   executing : {sql}")
    factory = get_session_factory()
    async with factory() as session:
        result = await session.execute(text(sql))
        columns = list(result.keys())
        rows = result.fetchall()
        records = [dict(zip(columns, row)) for row in rows]
        log.info(f"[NLIDB]   rows returned : {len(records)}")
        for i, record in enumerate(records):
            log.info(f"[NLIDB]   row {i+1}: {json.dumps(record, ensure_ascii=False, default=str)}")
        return records


# ── Explanation ───────────────────────────────────────────────────────────────

async def refine_sql(sql: str, error: str, ctx: UserContext, context: str = "") -> str:
    print(f"\n[NLIDB] refine_sql called")
    log.info(f"[NLIDB]   failing sql : {sql}")
    log.info(f"[NLIDB]   error       : {error}")
    log.info(f"[NLIDB]   calling LLM ({OPENAI_MODEL}) for SQL refinement ...")

    schema_text = _build_schema_prompt()
    user_context = _build_user_context(ctx)
    context_section = (
        f"CONVERSATION CONTEXT (for resolving references in the original question):\n{context}\n\n"
        if context else ""
    )
    response = await get_client().responses.create(
        model=OPENAI_MODEL,
        input=[
            {
                "role": "system",
                "content": (
                    "You are a MySQL query fixer. You will receive a failing SQL query and its error. "
                    "Return ONLY the corrected SQL SELECT query, nothing else. No explanation, no markdown.\n\n"
                    f"USER CONTEXT:\n{user_context}\n\n"
                    f"DATABASE SCHEMA:\n{schema_text}\n\n"
                    f"{context_section}"
                ),
            },
            {
                "role": "user",
                "content": f"Failing SQL:\n{sql}\n\nError:\n{error}",
            },
        ],
        temperature=0.0,
    )
    refined = response.output_text.strip()
    u = response.usage
    log.info(f"[NLIDB]   refined sql : {refined}")
    log.info(f"[NLIDB]   tokens — in: {u.input_tokens}, out: {u.output_tokens}, tot: {u.input_tokens + u.output_tokens}")
    return refined


async def explain_result(user_input: str, rows: list[dict[str, Any]], ctx: UserContext, context: str = "") -> str:
    print(f"\n[NLIDB] explain_result called")
    log.info(f"[NLIDB]   row count : {len(rows)}")

    if not rows:
        log.info(f"[NLIDB]   no rows — returning empty-result message")
        return "Inga resultat hittades för din fråga."

    result_text = json.dumps(rows[:200], ensure_ascii=False, default=str)

    today = date.today()
    weekday_index = today.weekday()  # Monday=0, Sunday=6
    _weekday_names = ["måndag", "tisdag", "onsdag", "torsdag", "fredag", "lördag", "söndag"]
    days_elapsed_this_week = weekday_index + 1

    if ctx["role"] == "athlete":
        role_context = (
            f"You are speaking directly to the athlete {ctx['first_name']}. "
            "Use first-person framing (e.g. 'Du har sovit...'). You do not need to address the first name.\n\n"
        )
    else:
        role_context = (
            f"You are speaking directly to the coach {ctx['first_name']}. "
            "The data shown may belong to one or more athletes on their team. "
            "Use third-person framing when referring to athletes (e.g. 'Spelaren har sovit...'). "
            "You do not need to address the first name.\n\n"
        )

    context_section = (
        f"CONVERSATION CONTEXT (background from earlier in this session — entries marked [SENASTE] "
        f"are most recent and carry the most weight; entries marked [ÄLDRE] are older background):\n"
        f"{context}\n\n"
        f"IMPORTANT: The user's CURRENT QUESTION is always the primary directive — explain the "
        f"current result directly and completely. Context is a secondary aid only: use it to keep "
        f"your explanation coherent with the conversation thread and to resolve references. Never "
        f"let prior topics dominate or redirect your explanation of the current data. When "
        f"[SENASTE] and [ÄLDRE] entries conflict, always follow [SENASTE].\n\n"
        if context else ""
    )

    log.info(f"[NLIDB]   calling LLM ({OPENAI_MODEL}) to explain results ...")
    response = await get_client().responses.create(
        model=OPENAI_MODEL,
        input=[
            {
                "role": "system",
                "content": (
                    "You are a sports data analyst for the Coachopt platform. "
                    "Explain the query result in clear, concise Swedish. "
                    "Focus on the data itself. Never mention SQL or databases. Assume that the user is non-technical. "
                    "Use language and terminology naturally associated with sports and health — for example "
                    "prefer 'återhämtning', 'intensitet', 'belastning', 'form' where they fit. "
                    f"{COACHOPT_DOMAIN_CONTEXT}\n"
                    f"{RATING_SCALE}\n"
                    f"{TERM_GLOSSARY}\n"
                    f"{role_context}"
                    f"{context_section}"
                    f"TODAY'S DATE: {today.isoformat()} ({_weekday_names[weekday_index]})\n\n"
                    "DATA COMPLETENESS RULE:\n"
                    "When the user's question implies a time period (e.g. a week, a month, last 7 days), "
                    "always state how many data points the answer is based on. If the question regards data from "
                    "Sleep reports and morning/daily reports, also include how many data points would be expected " 
                    "for that period. If the number is lower than expected, clearly note that the answer "
                    "is based on incomplete data and may not be fully representative. "
                    "For all other report types (e.g. Practice/Session reports), do not state an expected number of data points — only report how many are in the data. "
                    "Take into account what weekday it currently is. For example if a user asks about sleep average 'denna vecka/ i veckan' on" 
                    "a Wednesday, it is normal that only 2 data points exist since only 2 nights have passed between Monday and Wednesday)"
                    "Example: if asked about last week's average sleep and only 3 out of 7 nights are registered, "
                    "write something like: 'Ditt genomsnitt baseras på 3 av 7 nätter — resterande nätter saknar registrering, "
                    "så värdet kanske inte speglar hela veckan.' Never present an average or summary as definitive "
                    "when data is incomplete.\n\n"
                    "EMPTY RESULT RULE:\n"
                    "When total rows returned is 0, do NOT default to 'no data found'. Instead, reason about "
                    "whether 0 is itself a meaningful answer given the question. Examples:\n"
                    "- 'hur många pass missade jag?' with 0 rows → likely means 0 missed sessions, but you "
                    "cannot confirm this without attendance data. State that no absences were registered and "
                    "suggest the user verify by checking their full session history.\n"
                    "- 'hur ont i musklerna har jag haft?' with 0 rows → no muscle soreness registered in the period.\n"
                    "- 'hur har min sömn sett ut?' with 0 rows → genuinely no data, tell the user.\n"
                    "Use the question context and your knowledge of what each report type tracks to distinguish "
                    "between '0 is the answer' and 'data simply does not exist'.\n\n"
                    "RESPONSE STRUCTURE: Always write a short summary of 1–2 sentences first. "
                    "If more detail is relevant (e.g. per-day breakdown, individual values), add it after a line containing only '---'. "
                    "If the answer is simple and fully covered by the summary, omit the '---' and the detail section entirely.\n\n"
                    "SOURCE LABEL: Always end your response with a single italic line identifying "
                    "which report type the data comes from, based on the question, data and your knowledge of existing reports. "
                    "Use the English report name. Example: 'Källa: Daily report'. "
                    "If multiple report types are involved, list them separated by commas."
                ),
            },
            {
                "role": "user",
                "content": f"Question: {user_input}\n\nTotal rows returned: {len(rows)}\n\nResult data: {result_text}",
            },
        ],
        temperature=0.2,
    )

    explanation = response.output_text
    u = response.usage
    log.info(f"[NLIDB]   explanation:\n    {explanation[:300]}{'...' if len(explanation) > 300 else ''}")
    log.info(f"[NLIDB]   tokens — in: {u.input_tokens}, out: {u.output_tokens}, tot: {u.input_tokens + u.output_tokens}")
    return explanation


def _infer_topic(user_input: str) -> str:
    t = user_input.lower()
    if any(w in t for w in ["sov", "sömn", "sömnkvalitet", "sovit", "natt", "nätter"]):
        return "sömn"
    if any(w in t for w in ["intensitet", "belastning", "rpe", "ansträngning", "träningsintensitet"]):
        return "träningsintensitet"
    if any(w in t for w in ["trött", "trötthet", "utvilad", "återhämtad", "återhämtning"]):
        return "trötthet/återhämtning"
    if any(w in t for w in ["motivation", "motiverad"]):
        return "motivation"
    if any(w in t for w in ["energi", "pigg", "orklös"]):
        return "energi"
    if any(w in t for w in ["muskelömhet", "ömhet", "ont i muskl", "ont i kropp"]):
        return "muskelömhet"
    if any(w in t for w in ["stress", "stressnivå"]):
        return "stress"
    if any(w in t for w in ["kost", "mat", "ätit", "ätt", "näring", "nutrition"]):
        return "kost"
    if any(w in t for w in ["mental", "redblue", "red/blue", "röd", "blå"]):
        return "mental prestation"
    if any(w in t for w in ["prestat", "prestanda"]):
        return "prestation"
    if any(w in t for w in ["frånvar", "borta från", "missade pass", "missade träning"]):
        return "frånvaro"
    if any(w in t for w in ["skada", "skadat", "skadad", "ont om"]):
        return "skador"
    if any(w in t for w in ["match", "spel", "tävling"]):
        return "matchprestation"
    if any(w in t for w in ["test", "fystest", "kondition", "styrka"]):
        return "fysiska tester"
    if any(w in t for w in ["träning", "tränat", "pass", "session"]):
        return "träning"
    if any(w in t for w in ["form", "mående", "status", "skick", "allmän", "fysisk"]):
        return "allmänt mående"
    return ""


# ── Request handler ───────────────────────────────────────────────────────────

def build_context_summary(user_input: str, rows: list[dict], message: str = "") -> str:
    parts = [f"Fråga: '{user_input[:200]}'"]

    topic = _infer_topic(user_input)
    if topic:
        parts.append(f"Ämne: {topic}")

    if rows:
        dates = []
        for row in rows:
            for key, val in row.items():
                if ("date" in key.lower() or key.lower() in {"datum", "dag"}) and val:
                    try:
                        parsed = date.fromisoformat(str(val)[:10])
                        dates.append(parsed)
                    except (ValueError, TypeError):
                        pass
        if dates:
            lo, hi = min(dates).isoformat(), max(dates).isoformat()
            parts.append(f"Datumintervall: {lo}" if lo == hi else f"Datumintervall: {lo}–{hi}")

    if not rows:
        parts.append("inga resultat")
    else:
        user_ids = list({r["user_id"] for r in rows if "user_id" in r})
        if user_ids:
            parts.append(f"user_ids i svaret: {user_ids[:15]}")
        parts.append(f"Rader: {len(rows)}")

    if message:
        clean = message.replace("\n", " ").replace("---", "").strip()
        parts.append(f"Svar: '{clean[:1000]}'")

    summary = " | ".join(parts)
    print(f"\n[NLIDB] context_summary som sparas:")
    print(f"    {summary}")
    log.info(f"[NLIDB] query_data som sparas: {len(rows)} rad(er), {len(json.dumps(rows, default=str))} tecken")
    return summary


async def handle_request(user_input: str, ctx: UserContext, sql_context: str = "", full_context: str = "", query_data: str = "") -> dict:
    print(f"\n{'='*60}")
    log.info(f"[NLIDB] handle_request START")
    log.info(f"[NLIDB]   user input     : {user_input!r}")
    log.info(f"[NLIDB]   user context   : user_id={ctx['user_id']}, role={ctx['role']}, team_id={ctx['team_id']}")
    log.info(f"[NLIDB]   context loaded : {sql_context!r}" if sql_context else "[NLIDB]   context loaded : (ingen)")
    log.info(f"[NLIDB]   query_data     : {len(query_data)} tecken" if query_data else "[NLIDB]   query_data     : (ingen)")
    print(f"{'='*60}")

    try:
        sql = await generate_sql(user_input, ctx, sql_context, query_data)
    except Exception as exc:
        log.info(f"[NLIDB] ERROR in generate_sql: {exc}")
        return _err("llm_error", "Förlåt, något gick fel just nu. Försök igen om en stund.")

    if sql.strip().upper() == "CONTEXT_ANSWER":
        log.info(f"[NLIDB] LLM flagged question as answerable from context — skipping DB query")
        cached_rows = json.loads(query_data) if query_data else []
        try:
            message = await explain_result(user_input, cached_rows, ctx, full_context)
        except Exception as exc:
            log.info(f"[NLIDB]   explain_result failed ({exc}) — using fallback")
            message = "Baserat på föregående svar: " + query_data[:200]
        return {
            "status": "success",
            "type": "none",
            "data": {"rows": cached_rows, "count": len(cached_rows)},
            "message": message,
            "context_summary": build_context_summary(user_input, cached_rows, message),
            "query_data": query_data,
        }

    if sql.strip().upper() == "GREETING":
        log.info(f"[NLIDB] LLM flagged message as greeting")
        return {
            "status": "success",
            "type": "out_of_scope",
            "data": {},
            "message": "Hej! Ställ gärna en fråga om din träning så hjälper jag dig.",
        }

    if sql.strip().upper() == "THANKS":
        log.info(f"[NLIDB] LLM flagged message as thanks")
        return {
            "status": "success",
            "type": "out_of_scope",
            "data": {},
            "message": "Varsågod! Är det något annat jag kan hjälpa dig med?",
        }

    if sql.strip().upper() == "CANNOT_ANSWER":
        log.info(f"[NLIDB] LLM flagged question as out of scope — returning clarification")
        return {
            "status": "success",
            "type": "out_of_scope",
            "data": {},
            "message": (
                "Det verkar inte vara något jag kan hjälpa till med — den här tjänsten är kopplad "
                "till din tränings- och hälsodata. "
                "Prova att fråga om din träning, sömn, belastning eller statistik — "
                "till exempel: *\"Hur har min sömn sett ut den senaste veckan?\"*"
            ),
        }

    if sql.strip().upper() == "UNCLEAR_QUESTION":
        log.info(f"[NLIDB] LLM flagged question as unclear — returning clarification request")
        return {
            "status": "success",
            "type": "out_of_scope",
            "data": {},
            "message": (
                "Frågan är lite otydlig — kan du formulera om den? "
                "Tips: specificera gärna tidsperiod och vad du vill se. "
                "Till exempel: *\"Hur har min sömn sett ut den här veckan?\"* eller "
                "*\"Vilken belastning hade jag förra veckan?\"*"
            ),
        }

    if sql.strip().upper() == "ANALYTICAL_QUESTION":
        log.info(f"[NLIDB] LLM flagged question as too analytical — returning limitation message")
        return {
            "status": "success",
            "type": "out_of_scope",
            "data": {},
            "message": (
                "Det är en bra fråga, men den kräver en djupare analys som jag inte kan utföra. "
                "Jag är ett verktyg för att *hämta och presentera din registrerade data* — "
                "jag kan inte analysera orsaker, hitta samband eller dra slutsatser om varför något händer.\n\n"
                "Det jag kan hjälpa dig med är till exempel:\n"
                "- *\"Hur har min sömn sett ut den senaste månaden?\"*\n"
                "- *\"Vilken belastning har jag haft den senaste veckan?\"*\n"
                "- *\"Hur många träningspass har jag gjort i år?\"*\n\n"
                "För djupare analys rekommenderar vi att du pratar med din tränare."
            ),
        }

    valid, reason = validate_sql(sql)
    if not valid:
        log.info(f"[NLIDB] ERROR validation failed: {reason}")
        return _err("validation_error", "Förlåt, något gick fel just nu. Försök igen om en stund.")

    MAX_REFINE_ROUNDS = 2

    sql = enforce_limit(sql)

    for attempt in range(MAX_REFINE_ROUNDS + 1):
        print(f"\n[NLIDB] execution attempt {attempt + 1}/{MAX_REFINE_ROUNDS + 1}")
        try:
            rows = await execute_sql(sql)
            log.info(f"[NLIDB]   execution succeeded — {len(rows)} row(s)")
            break
        except Exception as exc:
            log.info(f"[NLIDB]   execution FAILED: {exc}")
            if attempt == MAX_REFINE_ROUNDS:
                log.info(f"[NLIDB] ERROR max refinement rounds reached — giving up")
                return _err("db_error", "Förlåt, något gick fel just nu. Försök igen om en stund.")
            try:
                refined = await refine_sql(sql, str(exc), ctx, sql_context)
            except Exception as refine_exc:
                log.info(f"[NLIDB] ERROR in refine_sql: {refine_exc}")
                return _err("llm_error", "Förlåt, något gick fel just nu. Försök igen om en stund.")
            valid, reason = validate_sql(refined)
            if not valid:
                log.info(f"[NLIDB] ERROR refined SQL failed validation: {reason}")
                return _err("validation_error", "Förlåt, något gick fel just nu. Försök igen om en stund.")
            sql = enforce_limit(refined)

    if not rows:
        log.info(f"[NLIDB] handle_request — 0 rows, letting explain_result interpret empty result")
        try:
            message = await explain_result(user_input, [], ctx, full_context)
        except Exception as exc:
            log.info(f"[NLIDB]   explain_result failed on empty rows ({exc})")
            message = "Jag hittade ingen data för det. Prova att ändra tidsperioden eller formulera frågan på ett annat sätt."
        log.info(f"[NLIDB] handle_request DONE — status=success, rows=0 (empty result)")
        print(f"{'='*60}\n")
        return {
            "status": "success",
            "type": "none",
            "data": {"rows": [], "count": 0},
            "message": message,
        }

    try:
        message = await explain_result(user_input, rows, ctx, full_context)
    except Exception as exc:
        log.info(f"[NLIDB]   explain_result failed ({exc}) — using fallback message")
        message = f"Hämtade {len(rows)} rader."

    result = {
        "status": "success",
        "type": "none",
        "data": {"rows": rows, "count": len(rows)},
        "message": message,
        "context_summary": build_context_summary(user_input, rows, message),
        "query_data": json.dumps(rows, ensure_ascii=False, default=str),
    }
    print(f"\n[NLIDB] handle_request DONE — status=success, rows={len(rows)}")
    print(f"{'='*60}\n")
    return result


def _err(error_type: str, message: str) -> dict:
    print(f"\n[NLIDB] handle_request DONE — status=error, type={error_type}, message={message!r}")
    print(f"{'='*60}\n")
    return {"status": "error", "type": error_type, "data": {}, "message": message}
