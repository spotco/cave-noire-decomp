// Crisp hand-crafted 8x8 1-bit dungeon tilesets for all 4 Cave Noire themes.
// '.' = light/LCD bg (0), '#' = dark/LCD ink (1).
//
// Canonical 16 tiles per theme (128 bytes/theme = 512 bytes for all 4 themes):
//  0: floor        1: floor_alt     2: wall_horiz    3: wall_vert
//  4: wall_corner  5: wall_block    6: pillar        7: crack
//  8: hole         9: stairs       10: exit_door    11: lava
// 12: bridge      13: warp         14: fairy_cage   15: fog

const SHARED_FUNCTIONAL = {
  // Cracked floor warning ("!!") — unmistakable diagonal jagged fissure on open light floor
  crack: [
    "........",
    "..#.....",
    "...#..#.",
    "..#..#..",
    "...##...",
    "..#..#..",
    ".#......",
    "........",
  ],
  // Deep pit / hole — rounded dark abyss with crisp rim
  hole: [
    "..####..",
    ".######.",
    "########",
    "########",
    "########",
    "########",
    ".######.",
    "..####..",
  ],
  // Stairs down — clean descending steps inside a crisp frame
  stairs: [
    "########",
    "#......#",
    "#..#####",
    "#..#...#",
    "#..#.###",
    "#..#.#.#",
    "#..#.#.#",
    "########",
  ],
  // Dungeon exit archway — bright open doorway with bold stone frame so it pops in wall row!
  exit_door: [
    "########",
    "##....##",
    "#......#",
    "#..##..#",
    "#..##..#",
    "#......#",
    "##....##",
    "##....##",
  ],
  // Lava / lethal hazard — bubbling wavy dark field (clearly distinct from hole & floor)
  lava: [
    "########",
    "#..##..#",
    "##....##",
    "########",
    "###..###",
    "#......#",
    "##.##.##",
    "########",
  ],
  // Wooden plank bridge over lava — horizontal planks with dark gaps & rails
  bridge: [
    "########",
    "........",
    "#.#..#.#",
    "........",
    "#.#..#.#",
    "........",
    "#.#..#.#",
    "########",
  ],
  // Warp tile — crisp concentric diamond portal pad (unmistakably a teleporter/warp!)
  warp: [
    "########",
    "#..##..#",
    "#.#..#.#",
    "##.##.##",
    "##.##.##",
    "#.#..#.#",
    "#..##..#",
    "########",
  ],
  // Fairy Cage — unmistakable arched prison bars with tiny fairy sparkle inside & lock base
  fairy_cage: [
    "########",
    "#.#..#.#",
    "#.#.##.#",
    "#.#..#.#",
    "#.#.##.#",
    "#......#",
    "###..###",
    "########",
  ],
  // Dark Fog of War — clean 50% diagonal checker (distinct from solid black hole/wall!)
  fog: [
    "#.#.#.#.",
    ".#.#.#.#",
    "#.#.#.#.",
    ".#.#.#.#",
    "#.#.#.#.",
    ".#.#.#.#",
    "#.#.#.#.",
    ".#.#.#.#",
  ],
};

export const DUNGEON_THEMES = {
  // Theme 0: Monster Dungeon — Smooth rounded beveled stone blocks
  theme0_monster: {
    label: "Monster Dungeon (Stone)",
    tiles: [
      // 0: floor (clean open floor with subtle 1px corner dot)
      [
        "........",
        "........",
        "........",
        "........",
        "........",
        "........",
        "........",
        ".......#",
      ],
      // 1: floor_alt (ultra-subtle 1px stone speck)
      [
        "........",
        "........",
        "..#.....",
        "........",
        "........",
        ".....#..",
        "........",
        "........",
      ],
      // 2: wall_horiz (smooth double-beveled stone slab)
      [
        "########",
        "#......#",
        "#.####.#",
        "#.####.#",
        "#......#",
        "#.####.#",
        "#......#",
        "########",
      ],
      // 3: wall_vert (smooth vertical stone column wall)
      [
        "########",
        "#..##..#",
        "#.#..#.#",
        "#.#..#.#",
        "#.#..#.#",
        "#.#..#.#",
        "#..##..#",
        "########",
      ],
      // 4: wall_corner (rounded stone corner cap)
      [
        "########",
        "#......#",
        "#.####.#",
        "#.#..#.#",
        "#.#..#.#",
        "#.####.#",
        "#......#",
        "########",
      ],
      // 5: wall_block (solid interior dungeon stone)
      [
        "########",
        "##....##",
        "#..##..#",
        "#.#..#.#",
        "#.#..#.#",
        "#..##..#",
        "##....##",
        "########",
      ],
      // 6: pillar (clean architectural Greek/stone column — unmistakable pillar!)
      [
        "########",
        ".######.",
        "..#..#..",
        "..#..#..",
        "..#..#..",
        "..#..#..",
        ".######.",
        "########",
      ],
      SHARED_FUNCTIONAL.crack,
      SHARED_FUNCTIONAL.hole,
      SHARED_FUNCTIONAL.stairs,
      SHARED_FUNCTIONAL.exit_door,
      SHARED_FUNCTIONAL.lava,
      SHARED_FUNCTIONAL.bridge,
      SHARED_FUNCTIONAL.warp,
      SHARED_FUNCTIONAL.fairy_cage,
      SHARED_FUNCTIONAL.fog,
    ],
  },

  // Theme 1: Gold Dungeon — Crisp chiseled staggered brickwork / masonry
  theme1_gold: {
    label: "Gold Dungeon (Brick)",
    tiles: [
      // 0: floor (clean open floor with subtle paving dot)
      [
        "........",
        "........",
        "........",
        "........",
        "........",
        "........",
        "......#.",
        "........",
      ],
      // 1: floor_alt (ultra-subtle 1px tile speck)
      [
        "........",
        ".#......",
        "........",
        "........",
        "........",
        "......#.",
        "........",
        "........",
      ],
      // 2: wall_horiz (crisp framed staggered brickwork!)
      [
        "########",
        "#..#...#",
        "#..#...#",
        "########",
        "#....#.#",
        "#....#.#",
        "########",
        "########",
      ],
      // 3: wall_vert (chiseled framed ashlar brick wall)
      [
        "########",
        "#.#....#",
        "#.#....#",
        "########",
        "#...#..#",
        "#...#..#",
        "########",
        "########",
      ],
      // 4: wall_corner (mitered vault corner stone)
      [
        "########",
        "##....##",
        "#.#..#.#",
        "#..##..#",
        "#..##..#",
        "#.#..#.#",
        "##....##",
        "########",
      ],
      // 5: wall_block (solid chiseled vault brick)
      [
        "########",
        "#..#...#",
        "#..#...#",
        "########",
        "#....#.#",
        "#....#.#",
        "########",
        "########",
      ],
      // 6: pillar (clean architectural square vault plinth)
      [
        "########",
        "#......#",
        ".######.",
        ".#.##.#.",
        ".#.##.#.",
        ".######.",
        "#......#",
        "########",
      ],
      SHARED_FUNCTIONAL.crack,
      SHARED_FUNCTIONAL.hole,
      SHARED_FUNCTIONAL.stairs,
      SHARED_FUNCTIONAL.exit_door,
      SHARED_FUNCTIONAL.lava,
      SHARED_FUNCTIONAL.bridge,
      SHARED_FUNCTIONAL.warp,
      SHARED_FUNCTIONAL.fairy_cage,
      SHARED_FUNCTIONAL.fog,
    ],
  },

  // Theme 2: Orb Dungeon — Jagged crystalline cavern walls
  theme2_orb: {
    label: "Orb Dungeon (Crystal)",
    tiles: [
      // 0: floor (clean open floor with subtle 1px corner dot)
      [
        "........",
        "........",
        "........",
        "........",
        "........",
        "........",
        "........",
        ".......#",
      ],
      // 1: floor_alt (ultra-subtle 1px crystal glint — never looks like spikes!)
      [
        "........",
        "........",
        "....#...",
        "........",
        "........",
        "..#.....",
        "........",
        "........",
      ],
      // 2: wall_horiz (crisp framed diagonal crystal facets!)
      [
        "########",
        "#.##..##",
        "##..##.#",
        "#..##..#",
        "#.###..#",
        "##..##.#",
        "#.##..##",
        "########",
      ],
      // 3: wall_vert (crisp framed crystal ridge wall)
      [
        "########",
        "##..#..#",
        "#..##.##",
        "#.###..#",
        "##..#..#",
        "#..##.##",
        "##..#..#",
        "########",
      ],
      // 4: wall_corner (clean faceted diamond crystal corner — no UFO!)
      [
        "########",
        "##....##",
        "#..##..#",
        "#.#..#.#",
        "#.#..#.#",
        "#..##..#",
        "##....##",
        "########",
      ],
      // 5: wall_block (deep cavern faceted crystal block)
      [
        "########",
        "###..###",
        "##.##.##",
        "#.#..#.#",
        "#.#..#.#",
        "##.##.##",
        "###..###",
        "########",
      ],
      // 6: pillar (clean architectural obelisk/crystal column)
      [
        "..####..",
        ".##..##.",
        ".#.##.#.",
        ".#.##.#.",
        ".#.##.#.",
        ".##..##.",
        "########",
        "########",
      ],
      SHARED_FUNCTIONAL.crack,
      SHARED_FUNCTIONAL.hole,
      SHARED_FUNCTIONAL.stairs,
      SHARED_FUNCTIONAL.exit_door,
      SHARED_FUNCTIONAL.lava,
      SHARED_FUNCTIONAL.bridge,
      SHARED_FUNCTIONAL.warp,
      SHARED_FUNCTIONAL.fairy_cage,
      SHARED_FUNCTIONAL.fog,
    ],
  },

  // Theme 3: Fairy Dungeon — Rounded cobblestone / bubble stones
  theme3_fairy: {
    label: "Fairy Dungeon (Cobble)",
    tiles: [
      // 0: floor (clean open floor with tiny 1px corner pebble)
      [
        "........",
        "........",
        "........",
        "........",
        "........",
        "........",
        "........",
        "#.......",
      ],
      // 1: floor_alt (ultra-subtle 1px pebble specks — never looks like a pickup!)
      [
        "........",
        "........",
        "..#.....",
        "........",
        "........",
        "......#.",
        "........",
        "........",
      ],
      // 2: wall_horiz (crisp framed overlapping round cobblestones!)
      [
        "########",
        "#..##..#",
        "#.#..#.#",
        "###..###",
        "#..##..#",
        "#.#..#.#",
        "#..##..#",
        "########",
      ],
      // 3: wall_vert (crisp framed vertical cobble wall)
      [
        "########",
        "#.#..#.#",
        "#..##..#",
        "##....##",
        "#.#..#.#",
        "#..##..#",
        "##....##",
        "########",
      ],
      // 4: wall_corner (clustered round cobbles in crisp frame)
      [
        "########",
        "#.##.###",
        "#.#..#.#",
        "####.###",
        "#..##..#",
        "#.#..#.#",
        "###.##.#",
        "########",
      ],
      // 5: wall_block (solid cobble fill)
      [
        "########",
        "#.##..##",
        "#.#..#.#",
        "###..###",
        "#..##..#",
        "#.#..#.#",
        "##..##.#",
        "########",
      ],
      // 6: pillar (clean architectural rounded stone column)
      [
        ".######.",
        "##....##",
        ".######.",
        ".#....#.",
        ".#.##.#.",
        ".######.",
        "##....##",
        "########",
      ],
      SHARED_FUNCTIONAL.crack,
      SHARED_FUNCTIONAL.hole,
      SHARED_FUNCTIONAL.stairs,
      SHARED_FUNCTIONAL.exit_door,
      SHARED_FUNCTIONAL.lava,
      SHARED_FUNCTIONAL.bridge,
      SHARED_FUNCTIONAL.warp,
      SHARED_FUNCTIONAL.fairy_cage,
      SHARED_FUNCTIONAL.fog,
    ],
  },
};

export const TILE_NAMES = [
  "floor",
  "floor_alt",
  "wall_horiz",
  "wall_vert",
  "wall_corner",
  "wall_block",
  "pillar",
  "crack",
  "hole",
  "stairs",
  "exit_door",
  "lava",
  "bridge",
  "warp",
  "fairy_cage",
  "fog",
];
