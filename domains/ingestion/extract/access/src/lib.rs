//! Earliest-arrival routing over journey patterns.
//!
//! The Python side (`access_bundle.py`) writes one folder per service date with flat tables;
//! this crate loads it ([`load`]), builds routes in which trips never overtake each other
//! ([`timetable`]) and answers earliest-arrival queries with RAPTOR ([`raptor`]).
//!
//! Numbers here are indices and seconds, bounded by the size of the Swiss network (fewer than
//! 2^32 stations and routes, times within a few days), so the integer casts are deliberate.
#![forbid(unsafe_code)]

pub mod alternatives;
pub mod compare;
pub mod disruption;
pub mod hexes;
pub mod hubs;
pub mod load;
pub mod modes;
pub mod profile;
pub mod raptor;
pub mod timetable;

pub use profile::{Profile, Work, profile};
pub use raptor::{Params, Scratch};
pub use timetable::Timetable;
