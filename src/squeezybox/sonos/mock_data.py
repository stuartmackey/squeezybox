"""Sample library for the mock backend. Artwork is generated locally, never real covers."""

from __future__ import annotations

ALBUMS: list[dict] = [
    {
        "key": "kind-of-blue",
        "title": "Kind of Blue",
        "artist": "Miles Davis",
        "genre": "Jazz",
        "art": True,
        "tracks": [
            ("So What", "9:22"),
            ("Freddie Freeloader", "9:46"),
            ("Blue in Green", "5:37"),
            ("All Blues", "11:33"),
            ("Flamenco Sketches", "9:26"),
        ],
    },
    {
        "key": "ten",
        "title": "Ten",
        "artist": "Pearl Jam",
        "genre": "Rock",
        "art": True,
        "tracks": [
            ("Once", "3:51"),
            ("Even Flow", "4:53"),
            ("Alive", "5:41"),
            ("Why Go", "3:20"),
            ("Black", "5:43"),
            ("Jeremy", "5:18"),
            ("Oceans", "2:41"),
            ("Porch", "3:30"),
            ("Garden", "4:58"),
            ("Deep", "4:18"),
            ("Release", "9:10"),
        ],
    },
    {
        "key": "born-to-run",
        "title": "Born to Run",
        "artist": "Bruce Springsteen",
        "genre": "Rock",
        "art": True,
        "tracks": [
            ("Thunder Road", "4:49"),
            ("Tenth Avenue Freeze-Out", "3:11"),
            ("Night", "3:00"),
            ("Backstreets", "6:30"),
            ("Born to Run", "4:30"),
            ("She's the One", "4:30"),
            ("Meeting Across the River", "3:18"),
            ("Jungleland", "9:33"),
        ],
    },
    {
        "key": "mezzanine",
        "title": "Mezzanine",
        "artist": "Massive Attack",
        "genre": "Electronic",
        "art": True,
        "tracks": [
            ("Angel", "6:19"),
            ("Risingson", "4:58"),
            ("Teardrop", "5:30"),
            ("Inertia Creeps", "5:56"),
            ("Exchange", "4:11"),
            ("Dissolved Girl", "6:07"),
            ("Man Next Door", "5:55"),
            ("Black Milk", "6:20"),
            ("Mezzanine", "5:54"),
            ("Group Four", "8:13"),
        ],
    },
    {
        "key": "brothers-in-arms",
        "title": "Brothers in Arms",
        "artist": "Dire Straits",
        "genre": "Rock",
        "art": True,
        "tracks": [
            ("So Far Away", "5:12"),
            ("Money for Nothing", "8:26"),
            ("Walk of Life", "4:12"),
            ("Your Latest Trick", "6:33"),
            ("Why Worry", "8:31"),
            ("Ride Across the River", "6:58"),
            ("The Man's Too Strong", "4:40"),
            ("One World", "3:40"),
            ("Brothers in Arms", "6:55"),
        ],
    },
    {
        # No artwork, to exercise the missing-artwork path.
        "key": "chet-baker-sings",
        "title": "Chet Baker Sings",
        "artist": "Chet Baker",
        "genre": "Jazz",
        "art": False,
        "tracks": [
            ("That Old Feeling", "3:00"),
            ("It's Always You", "3:33"),
            ("Like Someone in Love", "2:59"),
            ("My Ideal", "3:07"),
            ("I've Never Been in Love Before", "3:27"),
            ("My Buddy", "3:02"),
            ("But Not for Me", "3:03"),
            ("Time After Time", "2:45"),
            ("I Get Along Without You Very Well", "2:59"),
            ("My Funny Valentine", "2:20"),
            ("There Will Never Be Another You", "2:59"),
            ("The Thrill Is Gone", "2:50"),
        ],
    },
    {
        "key": "pink-moon",
        "title": "Pink Moon",
        "artist": "Nick Drake",
        "genre": "Folk",
        "art": True,
        "tracks": [
            ("Pink Moon", "2:04"),
            ("Place to Be", "2:43"),
            ("Road", "2:02"),
            ("Which Will", "2:58"),
            ("Horn", "1:23"),
            ("Things Behind the Sun", "3:56"),
            ("Know", "2:26"),
            ("Parasite", "3:36"),
            ("Free Ride", "3:06"),
            ("Harvest Breed", "1:37"),
            ("From the Morning", "2:30"),
        ],
    },
    {
        # Long artist and album names, to exercise scrolling.
        "key": "lift-your-skinny-fists",
        "title": "Lift Your Skinny Fists Like Antennas to Heaven",
        "artist": "Godspeed You! Black Emperor",
        "genre": "Post-rock",
        "art": True,
        "tracks": [
            ("Storm: Lift Yr. Skinny Fists, Like Antennas to Heaven", "22:32"),
            ("Static: Terrible Canyons of Static", "22:35"),
            ("Sleep: Murray Ostril / They Don't Sleep Anymore on the Beach", "23:17"),
            ("Antennas to Heaven: Moya Sings Baby-O", "18:57"),
        ],
    },
]

PLAYLISTS: list[dict] = [
    {
        "key": "sunday-morning",
        "title": "Sunday Morning",
        "tracks": [
            ("kind-of-blue", 2),
            ("pink-moon", 0),
            ("chet-baker-sings", 9),
            ("mezzanine", 2),
            ("pink-moon", 10),
            ("brothers-in-arms", 8),
        ],
    },
    {
        "key": "dinner-party",
        "title": "Dinner Party",
        "tracks": [
            ("kind-of-blue", 0),
            ("chet-baker-sings", 2),
            ("kind-of-blue", 3),
            ("chet-baker-sings", 7),
            ("mezzanine", 0),
        ],
    },
]

RADIO: list[dict] = [
    {
        "key": "bbc-radio-3",
        "title": "BBC Radio 3",
        "art": True,
        "now_playing": [
            ("Clair de lune", "Claude Debussy"),
            ("The Lark Ascending", "Ralph Vaughan Williams"),
            ("Gymnopédie No. 1", "Erik Satie"),
        ],
    },
    {
        "key": "bbc-radio-6-music",
        "title": "BBC Radio 6 Music",
        "art": True,
        "now_playing": [
            ("Maria También", "Khruangbin"),
            ("Teardrop", "Massive Attack"),
            ("Lua", "Bright Eyes"),
        ],
    },
    {
        # No artwork and no song metadata, as many stations behave.
        "key": "jazz-fm",
        "title": "Jazz FM",
        "art": False,
        "now_playing": [],
    },
]

# Favourites point at other library items by mock id.
FAVOURITES: list[str] = [
    "album:kind-of-blue",
    "radio:bbc-radio-6-music",
    "radio:bbc-radio-3",
    "playlist:sunday-morning",
    "album:mezzanine",
    "radio:jazz-fm",
]

ROOMS: list[dict] = [
    {"id": "RINCON_MOCK_LIVING", "name": "Living Room", "ip": "192.168.5.40", "volume": 28},
    {"id": "RINCON_MOCK_KITCHEN", "name": "Kitchen", "ip": "192.168.5.41", "volume": 22},
    {"id": "RINCON_MOCK_STUDY", "name": "Study", "ip": "192.168.5.42", "volume": 18},
    {
        "id": "RINCON_MOCK_BEDROOM",
        "name": "Bedroom",
        "ip": "192.168.5.43",
        "volume": 12,
        "online": False,
    },
]


def parse_duration(text: str) -> int:
    seconds = 0
    for part in text.split(":"):
        seconds = seconds * 60 + int(part)
    return seconds
